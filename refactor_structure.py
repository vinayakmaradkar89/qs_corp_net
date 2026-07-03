import os
import shutil
import urllib.parse
from bs4 import BeautifulSoup

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SITE_DIR = os.path.join(BASE_DIR, "qsprocorp.net")

def main():
    if not os.path.exists(SITE_DIR):
        print(f"Error: Site directory does not exist: {SITE_DIR}")
        return

    # Step 1: Find all HTML files and identify which ones are nested in an "index" folder
    html_files = []
    for root, dirs, files in os.walk(SITE_DIR):
        for file in files:
            if file.endswith(".html"):
                html_files.append(os.path.join(root, file))

    print(f"Found {len(html_files)} total HTML files.")

    # Create mapping of old_abs_path -> new_abs_path
    move_map = {}
    for filepath in html_files:
        dir_name = os.path.dirname(filepath)
        base_name = os.path.basename(filepath)
        
        # Check if the file is index.html and its parent folder is named "index"
        if base_name == "index.html" and os.path.basename(dir_name) == "index":
            parent_dir = os.path.dirname(dir_name)
            new_path = os.path.join(parent_dir, "index.html")
            move_map[filepath] = new_path
        else:
            # For other HTML files (e.g. index_post_type_job_listing_p_836.html in the root), they don't move
            move_map[filepath] = filepath

    moved_count = len([k for k, v in move_map.items() if k != v])
    print(f"Identified {moved_count} nested index.html files to move up one level.")

    # Step 2: Process each HTML file, rewrite all links, and write to new location
    for old_path, new_path in move_map.items():
        if not os.path.exists(old_path):
            continue
            
        print(f"Processing links in: {old_path}")
        with open(old_path, "r", encoding="utf-8", errors="ignore") as f:
            html_content = f.read()

        soup = BeautifulSoup(html_content, "html.parser")
        
        old_dir = os.path.dirname(old_path)
        new_dir = os.path.dirname(new_path)
        
        # Helper to rewrite link attributes
        def rewrite_link(link):
            if not link:
                return link
            link = link.strip()
            # Skip absolute URLs, mailto, tel, hashes
            if (link.startswith("http://") or 
                link.startswith("https://") or 
                link.startswith("//") or 
                link.startswith("#") or 
                link.startswith("mailto:") or 
                link.startswith("tel:") or 
                link.startswith("javascript:") or 
                link.startswith("data:")):
                return link
                
            # Parse target url (strip query and fragments for path resolution)
            parsed = urllib.parse.urlparse(link)
            target_path = parsed.path
            
            if not target_path:
                # Just query or fragment, resolve to current file
                return link
                
            # Resolve target path relative to the old directory
            target_abs = os.path.abspath(os.path.join(old_dir, target_path))
            
            # If the target is one of the moved HTML files, update it to the new path!
            if target_abs in move_map:
                target_abs = move_map[target_abs]
                
            # Compute new relative path from the new directory of the current file to the target
            new_rel_path = os.path.relpath(target_abs, new_dir)
            new_rel_path = new_rel_path.replace("\\", "/")
            
            # Reconstruct the link with original queries and fragments
            new_link = urllib.parse.urlunparse((
                "", "", new_rel_path, parsed.params, parsed.query, parsed.fragment
            ))
            return new_link

        # Rewrite standard links
        for tag in soup.find_all(href=True):
            tag["href"] = rewrite_link(tag["href"])
            
        # Rewrite image and script sources
        for tag in soup.find_all(src=True):
            tag["src"] = rewrite_link(tag["src"])

        # Rewrite srcset sources
        for tag in soup.find_all(srcset=True):
            srcset = tag["srcset"]
            parts = []
            for part in srcset.split(","):
                part = part.strip()
                if not part:
                    continue
                subparts = part.split()
                if subparts:
                    img_url = subparts[0]
                    desc = " ".join(subparts[1:])
                    new_img_url = rewrite_link(img_url)
                    parts.append(f"{new_img_url} {desc}".strip())
            tag["srcset"] = ", ".join(parts)

        # Rewrite data-src attributes
        for tag in soup.find_all():
            for attr in ["data-src", "data-lazy-src", "data-orig-file"]:
                if tag.get(attr):
                    tag[attr] = rewrite_link(tag[attr])

        # Write to new path (ensure directory exists)
        os.makedirs(os.path.dirname(new_path), exist_ok=True)
        with open(new_path, "w", encoding="utf-8") as f:
            f.write(str(soup))

    # Step 3: Delete the old nested HTML files and their parent "index" directories
    for old_path, new_path in move_map.items():
        if old_path != new_path:
            # Delete old file
            if os.path.exists(old_path):
                os.remove(old_path)
            
            # Check if parent directory is empty, and delete it
            old_dir = os.path.dirname(old_path)
            if os.path.exists(old_dir) and os.path.basename(old_dir) == "index":
                try:
                    if not os.listdir(old_dir):
                        os.rmdir(old_dir)
                        print(f"Deleted empty folder: {old_dir}")
                except Exception as e:
                    print(f"Could not delete folder {old_dir}: {e}")

    print("\nRefactoring structure completed successfully!")

if __name__ == "__main__":
    main()
