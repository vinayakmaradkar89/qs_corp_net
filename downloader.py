import os
import sys
import re
import urllib.parse
import requests
from bs4 import BeautifulSoup
import time
import urllib3

# Disable SSL warnings
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

TIMESTAMP = "20250325141315"
TARGET_DOMAIN = "qsprocorp.net"
START_URL = "https://qsprocorp.net/"

# Base directories
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
OUTPUT_DIR = os.path.join(BASE_DIR, TARGET_DOMAIN)
EXTERNAL_DIR = os.path.join(BASE_DIR, "external")

# Ensure base directories exist
os.makedirs(OUTPUT_DIR, exist_ok=True)
os.makedirs(EXTERNAL_DIR, exist_ok=True)

# Tracking sets
crawled_pages = set()  # set of original URLs (normalized)
downloaded_assets = {}  # original_url -> local_absolute_path
crawl_queue = [START_URL]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}

def clean_url_for_path(url):
    """Strip protocol, fragments, and queries for mapping to folder paths."""
    parsed = urllib.parse.urlparse(url)
    netloc = parsed.netloc.lower()
    if netloc.startswith("www."):
        netloc = netloc[4:]
    path = parsed.path
    return netloc, path, parsed.query

def get_normalized_info(url, current_page_original=None):
    """Normalize any URL (absolute, relative, Wayback) into standard parts."""
    if not url:
        return None
    url = url.strip()
    if url.startswith("#") or url.startswith("javascript:") or url.startswith("data:") or url.startswith("tel:") or url.startswith("mailto:"):
        return None

    # Handle Wayback URLs
    if "web.archive.org/web/" in url:
        # Match pattern: https://web.archive.org/web/TIMESTAMP[modifier]/ORIGINAL_URL
        match = re.match(r"https?://web\.archive\.org/web/(\d+)([^/]*)/(.*)", url)
        if match:
            orig_url = match.group(3)
            if not orig_url.startswith("http"):
                orig_url = "https://" + orig_url
            url = orig_url
        else:
            return None

    # Resolve relative URLs
    if current_page_original:
        if url.startswith("/") and not url.startswith("//"):
            # Root-relative URL on original site
            parsed_base = urllib.parse.urlparse(current_page_original)
            url = f"{parsed_base.scheme}://{parsed_base.netloc}{url}"
        elif url.startswith("//"):
            url = "https:" + url
        else:
            url = urllib.parse.urljoin(current_page_original, url)
    else:
        if url.startswith("//"):
            url = "https:" + url
        elif not url.startswith("http"):
            url = "https://" + TARGET_DOMAIN + "/" + url

    # Parse and clean
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https"):
        return None

    # Reconstruction
    clean_orig_url = urllib.parse.urlunparse((
        parsed.scheme,
        parsed.netloc,
        parsed.path,
        parsed.params,
        parsed.query,
        ""
    ))

    # Wayback direct download URL (using id_ modifier)
    wayback_url = f"https://web.archive.org/web/{TIMESTAMP}id_/{clean_orig_url}"

    return {
        "original": clean_orig_url,
        "wayback": wayback_url,
        "netloc": parsed.netloc,
        "path": parsed.path,
        "query": parsed.query
    }

def get_local_path(info, expected_type):
    """Map normalized URL info to an absolute local filepath."""
    netloc, path, query = clean_url_for_path(info["original"])
    
    # Strip leading slashes to prevent os.path.join from treating them as absolute paths
    while path.startswith('/'):
        path = path[1:]
    
    # Check if it's an asset or page
    _, ext = os.path.splitext(path.lower())
    is_asset = expected_type in ("css", "js", "image", "font") or (ext in [
        ".css", ".js", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".woff", ".woff2", ".ttf", ".otf", ".eot", ".mp4", ".pdf", ".ico"
    ])

    if is_asset:
        # Static asset path
        if not path:
            path = "index.html"
            
        # Ensure correct extension for dynamically loaded assets (like google fonts api)
        if expected_type == "css" and not path.endswith(".css"):
            path += ".css"
        elif expected_type == "js" and not path.endswith(".js"):
            path += ".js"
            
        if netloc == TARGET_DOMAIN:
            local_path = os.path.join(OUTPUT_DIR, path)
        else:
            local_path = os.path.join(EXTERNAL_DIR, netloc, path)
    else:
        # HTML Page path
        if not path or path.endswith("/"):
            path_base = os.path.join(path, "index")
        else:
            path_base = path
            
        if query:
            clean_query = re.sub(r"[^a-zA-Z0-9_\-]", "_", query)
            path = f"{path_base}_{clean_query}.html"
        else:
            if not path_base.endswith(".html") and not path_base.endswith(".php"):
                path = path_base + "/index.html"
            elif path_base.endswith(".php"):
                path = path_base[:-4] + ".html"
            else:
                path = path_base
                
        if netloc == TARGET_DOMAIN:
            local_path = os.path.join(OUTPUT_DIR, path)
        else:
            # External HTML pages (should not crawl but if downloaded, goes to external folder)
            local_path = os.path.join(EXTERNAL_DIR, netloc, path)

    return os.path.abspath(local_path)

def download_file(wayback_url, local_path):
    """Download the file from Wayback Machine and save to local_path."""
    if os.path.exists(local_path):
        return True

    print(f"Downloading: {wayback_url}")
    print(f"         to: {local_path}")
    try:
        # Wayback Machine sometimes returns 404 or 403 on specific files, or requires retries
        for attempt in range(3):
            try:
                response = requests.get(wayback_url, headers=HEADERS, timeout=15, verify=False)
                if response.status_code == 200:
                    # Ensure directory exists
                    os.makedirs(os.path.dirname(local_path), exist_ok=True)
                    with open(local_path, "wb") as f:
                        f.write(response.content)
                    return True
                elif response.status_code == 404:
                    print(f"Warning: 404 Not Found for {wayback_url}")
                    return False
                else:
                    print(f"Warning: Status {response.status_code} on attempt {attempt+1} for {wayback_url}")
            except requests.RequestException as re_err:
                print(f"Attempt {attempt+1} failed: {re_err}")
            time.sleep(1)
    except Exception as e:
        print(f"Error downloading {wayback_url}: {e}")
    return False

def process_css_content(css_path, css_orig_url):
    """Read a local CSS file, extract sub-resources (fonts, imports, images), download them, and rewrite CSS."""
    if not os.path.exists(css_path):
        return

    with open(css_path, "r", encoding="utf-8", errors="ignore") as f:
        content = f.read()

    # Regex for url(...)
    url_pattern = re.compile(r"url\(\s*([\'\"]?)(.*?)\1\s*\)")
    
    modified = False
    
    def replace_url(match):
        nonlocal modified
        quote = match.group(1)
        res_url = match.group(2).strip()
        
        # Skip empty or data URLs
        if not res_url or res_url.startswith("data:") or res_url.startswith("#"):
            return match.group(0)
            
        # Determine expected type
        _, ext = os.path.splitext(res_url.lower())
        expected = "image"
        if ext in (".woff", ".woff2", ".ttf", ".otf", ".eot", ".svg"):
            expected = "font"
        elif ext in (".css"):
            expected = "css"
            
        # Resolve URL relative to the CSS original URL
        info = get_normalized_info(res_url, current_page_original=css_orig_url)
        if not info:
            return match.group(0)
            
        # Get local path
        local_p = get_local_path(info, expected)
        
        # Download resource
        success = download_file(info["wayback"], local_p)
        if success:
            downloaded_assets[info["original"]] = local_p
            # If it's a CSS file, recursively process it!
            if expected == "css":
                process_css_content(local_p, info["original"])
                
            # Compute relative path from CSS file directory to the resource
            rel_p = os.path.relpath(local_p, os.path.dirname(css_path))
            rel_p = rel_p.replace("\\", "/")
            modified = True
            return f"url({quote}{rel_p}{quote})"
            
        return match.group(0)

    new_content = url_pattern.sub(replace_url, content)
    
    if modified:
        with open(css_path, "w", encoding="utf-8") as f:
            f.write(new_content)

def process_asset(url, expected_type, current_page_orig):
    """Normalize, download, and return the local relative path for an asset."""
    info = get_normalized_info(url, current_page_orig)
    if not info:
        return url

    orig_url = info["original"]
    
    # If already downloaded, get relative path
    if orig_url in downloaded_assets:
        local_p = downloaded_assets[orig_url]
    else:
        local_p = get_local_path(info, expected_type)
        success = download_file(info["wayback"], local_p)
        if success:
            downloaded_assets[orig_url] = local_p
            if expected_type == "css":
                # Scan stylesheet for fonts/images
                process_css_content(local_p, orig_url)
        else:
            # If failed, return Wayback URL so it at least works online
            return info["wayback"]

    # Compute relative path from current page's output dir to asset's local path
    current_page_local = get_local_path(get_normalized_info(current_page_orig), "html")
    rel_p = os.path.relpath(local_p, os.path.dirname(current_page_local))
    return rel_p.replace("\\", "/")

def crawl_and_download_page(page_url):
    """Download HTML, parse all assets & links, recursively crawl, rewrite paths, and save."""
    info = get_normalized_info(page_url)
    if not info:
        return

    orig_url = info["original"]
    if orig_url in crawled_pages:
        return

    print(f"\n==========================================")
    print(f"Crawling HTML page: {orig_url}")
    print(f"==========================================")
    
    local_page_path = get_local_path(info, "html")
    
    # Make sure we don't redownload HTML if already downloaded, but we do need to parse links for recursive crawl.
    # In a full crawl, it's safer to download fresh to process it.
    os.makedirs(os.path.dirname(local_page_path), exist_ok=True)
    
    # Download raw page content
    temp_local = local_page_path + ".tmp"
    if not download_file(info["wayback"], temp_local):
        print(f"Failed to download HTML page: {orig_url}")
        if os.path.exists(temp_local):
            os.remove(temp_local)
        return

    crawled_pages.add(orig_url)

    # Read and parse HTML
    with open(temp_local, "r", encoding="utf-8", errors="ignore") as f:
        html_content = f.read()

    os.remove(temp_local) # Clean up temp

    soup = BeautifulSoup(html_content, "html.parser")

    # 1. Process Stylesheets (<link rel="stylesheet">)
    for link in soup.find_all("link", rel=lambda r: r and "stylesheet" in r.lower()):
        if link.get("href"):
            local_rel = process_asset(link["href"], "css", orig_url)
            link["href"] = local_rel

    # 2. Process Scripts (<script src="...">)
    for script in soup.find_all("script", src=True):
        local_rel = process_asset(script["src"], "js", orig_url)
        script["src"] = local_rel

    # 3. Process Images (<img>, <source>, <link rel="icon">, etc.)
    for img in soup.find_all(["img", "source"], src=True):
        local_rel = process_asset(img["src"], "image", orig_url)
        img["src"] = local_rel
        # Handle srcset if present
        if img.get("srcset"):
            # Srcset contains comma-separated URLs with widths, e.g. "image-300x300.png 300w, image.png 1000w"
            srcset_parts = []
            for part in img["srcset"].split(","):
                part = part.strip()
                if not part:
                    continue
                subparts = part.split()
                if subparts:
                    img_url = subparts[0]
                    desc = " ".join(subparts[1:])
                    local_img_rel = process_asset(img_url, "image", orig_url)
                    srcset_parts.append(f"{local_img_rel} {desc}".strip())
            img["srcset"] = ", ".join(srcset_parts)
            
    # Process other img elements with data-src or data-lazy-src (common in WP themes)
    for img in soup.find_all("img"):
        for attr in ["data-src", "data-lazy-src", "data-orig-file"]:
            if img.get(attr):
                local_rel = process_asset(img[attr], "image", orig_url)
                img[attr] = local_rel

    for link in soup.find_all("link", rel=lambda r: r and any(x in r.lower() for x in ["icon", "apple-touch-icon", "shortcut"])):
        if link.get("href"):
            local_rel = process_asset(link["href"], "image", orig_url)
            link["href"] = local_rel

    # 4. Extract and rewrite anchor links (<a>)
    for a in soup.find_all("a", href=True):
        href = a["href"]
        link_info = get_normalized_info(href, orig_url)
        if not link_info:
            continue
            
        link_orig = link_info["original"]
        parsed_link = urllib.parse.urlparse(link_orig)
        link_domain = parsed_link.netloc.lower()
        if link_domain.startswith("www."):
            link_domain = link_domain[4:]
            
        # If internal link, add to crawl queue and rewrite to relative local page
        if link_domain == TARGET_DOMAIN:
            # Exclude login/register pages and feeds to avoid crawling spam/auth loops
            is_valid_page = True
            for pattern in ["wp-login", "wp-admin", "feed/", "xmlrpc", "lostpassword", "action=register", "wc-ajax"]:
                if pattern in link_orig:
                    is_valid_page = False
                    break
                    
            if is_valid_page:
                if link_orig not in crawled_pages and link_orig not in crawl_queue:
                    crawl_queue.append(link_orig)
                
                # Get local path for this link
                link_local_p = get_local_path(link_info, "html")
                rel_link = os.path.relpath(link_local_p, os.path.dirname(local_page_path))
                a["href"] = rel_link.replace("\\", "/")
            else:
                # Rewrite to online Wayback page or leave as is
                a["href"] = link_info["wayback"]
        else:
            # External link, leave as absolute
            pass

    # Save HTML file
    with open(local_page_path, "w", encoding="utf-8") as f:
        f.write(str(soup))
    print(f"Saved crawled page: {local_page_path}")

def main():
    start_time = time.time()
    
    print("Starting crawl of Wayback Machine snapshot...")
    print(f"Target: {START_URL}")
    print(f"Output directory: {OUTPUT_DIR}")
    
    # Process the crawl queue
    pages_count = 0
    while crawl_queue:
        current_page = crawl_queue.pop(0)
        # Double check visited
        normalized_info = get_normalized_info(current_page)
        if not normalized_info or normalized_info["original"] in crawled_pages:
            continue
            
        crawl_and_download_page(current_page)
        pages_count += 1
        
        # Sleep to avoid rate limiting
        time.sleep(0.5)

    duration = time.time() - start_time
    print(f"\n==========================================")
    print(f"Crawl Completed!")
    print(f"Total HTML pages crawled: {pages_count}")
    print(f"Total assets downloaded: {len(downloaded_assets)}")
    print(f"Time elapsed: {duration:.2f} seconds")
    print(f"==========================================")

if __name__ == "__main__":
    main()
