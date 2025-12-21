import sys
import pandas as pd
from PyQt5.QtWidgets import (QApplication, QMainWindow, QVBoxLayout, QHBoxLayout, 
                             QWidget, QLabel, QLineEdit, QPushButton, QComboBox, 
                             QTableView, QProgressBar, QTextEdit, QSplitter, QMessageBox,
                             QFileDialog, QGroupBox, QTabWidget, QCheckBox)
from PyQt5.QtCore import Qt, QAbstractTableModel, QVariant, QThread, pyqtSignal
from PyQt5.QtGui import QFont
import requests
from bs4 import BeautifulSoup
import time
import random
from fake_useragent import UserAgent
import re
from urllib.parse import quote, urljoin
import json
import csv
import os
from browser_manager import GoogleScholarBrowserScraper
scholarly = None  # lazy-imported when needed to avoid build-time UA errors

class PandasModel(QAbstractTableModel):
    def __init__(self, data):
        super().__init__()
        self._data = data

    def rowCount(self, parent=None):
        return len(self._data)

    def columnCount(self, parent=None):
        return len(self._data.columns)

    def data(self, index, role=Qt.DisplayRole):
        if role == Qt.DisplayRole:
            value = self._data.iloc[index.row(), index.column()]
            return str(value) if pd.notna(value) else ""
        return QVariant()

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role == Qt.DisplayRole:
            if orientation == Qt.Horizontal:
                return str(self._data.columns[section])
            else:
                return str(section + 1)
        return QVariant()

class AdvancedScrapingWorker(QThread):
    progress_updated = pyqtSignal(int)
    status_updated = pyqtSignal(str)
    data_ready = pyqtSignal(pd.DataFrame)
    error_occurred = pyqtSignal(str)
    metrics_updated = pyqtSignal(dict)

    def __init__(self, author_name, email, year_range, source, use_profile_scraping=False, use_browser_scraping=False, use_zenrows=False, zenrows_apikey=None, use_oxylabs=False, oxylabs_username=None, oxylabs_password=None):
        super().__init__()
        self.author_name = author_name
        self.email = email
        self.year_range = year_range
        self.source = source
        self.use_profile_scraping = use_profile_scraping
        self.use_browser_scraping = use_browser_scraping
        self.use_zenrows = use_zenrows
        self.zenrows_apikey = zenrows_apikey
        self.use_oxylabs = use_oxylabs
        self.oxylabs_username = oxylabs_username
        self.oxylabs_password = oxylabs_password
        self.browser_scraper = None
        
        # Extract start_year and end_year from year_range
        if year_range and len(year_range) == 2:
            self.start_year = year_range[0]
            self.end_year = year_range[1]
        else:
            self.start_year = None
            self.end_year = None
            
        self.session = requests.Session()
        self.setup_session()

    def setup_session(self):
        """Setup session with proper headers and configuration for better anti-detection"""
        # More diverse and recent user agents
        user_agents = [
            'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36',
            'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36',
            'Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:122.0) Gecko/20100101 Firefox/122.0',
            'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.2 Safari/605.1.15',
            'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36',
            'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Edge/121.0.0.0 Safari/537.36'
        ]
        
        # Add more realistic headers that vary slightly
        accept_languages = [
            'en-US,en;q=0.9',
            'en-US,en;q=0.8,es;q=0.7',
            'en-GB,en;q=0.9,en-US;q=0.8'
        ]
        
        self.session.headers.update({
            'User-Agent': random.choice(user_agents),
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7',
            'Accept-Language': random.choice(accept_languages),
            'Accept-Encoding': 'gzip, deflate, br',
            'Connection': 'keep-alive',
            'Upgrade-Insecure-Requests': '1',
            'Sec-Fetch-Dest': 'document',
            'Sec-Fetch-Mode': 'navigate',
            'Sec-Fetch-Site': 'none',
            'Sec-Fetch-User': '?1',
            'Cache-Control': 'max-age=0',
            'DNT': '1',
            'Sec-CH-UA': '"Not A(Brand";v="99", "Google Chrome";v="121", "Chromium";v="121"',
            'Sec-CH-UA-Mobile': '?0',
            'Sec-CH-UA-Platform': '"Windows"'
        })
        
        # Enable cookie persistence
        self.session.cookies.clear()
        
        # Set reasonable timeouts
        self.session.timeout = 30

    def random_delay(self, min_delay=1, max_delay=3):
        """Add random delay to avoid being detected as bot"""
        time.sleep(random.uniform(min_delay, max_delay))
    
    def exponential_backoff(self, attempt, base_delay=10):
        """Implement exponential backoff for rate limiting with longer delays"""
        # More aggressive backoff for Google Scholar
        delay = base_delay * (2 ** attempt) + random.uniform(0, 5)
        max_delay = 120  # Cap at 2 minutes
        return min(delay, max_delay)
    
    def fetch_html_via_oxylabs(self, url, max_retries=3):
        """Fetch HTML content for a URL via Oxylabs Realtime when enabled.
        Returns HTML string or None if unavailable/failed.
        """
        if not getattr(self, 'use_oxylabs', False):
            return None
        if not self.oxylabs_username or not self.oxylabs_password:
            return None

        attempt = 0
        while attempt < max_retries:
            try:
                payload = {"url": url, "source": "google"}
                response = requests.post(
                    "https://realtime.oxylabs.io/v1/queries",
                    auth=(self.oxylabs_username, self.oxylabs_password),
                    json=payload,
                    timeout=30,
                )
                response.raise_for_status()
                data = response.json()
                results = data.get("results")
                if isinstance(results, list) and results:
                    content = results[0].get("content")
                    if content:
                        return content
                time.sleep(self.exponential_backoff(attempt))
                attempt += 1
            except Exception:
                time.sleep(self.exponential_backoff(attempt))
                attempt += 1
        return None
    
    def generate_name_variations(self, author_name):
        """Generate different variations of the author name for better matching"""
        variations = [author_name]  # Start with original name
        
        name_parts = author_name.strip().split()
        if len(name_parts) >= 2:
            first_name = name_parts[0]
            last_name = name_parts[-1]
            
            # Add abbreviated first name variations
            first_initial = first_name[0].upper()
            variations.extend([
                f"{first_initial} {last_name}",           # "A Abdedaiem"
                f"{first_initial}. {last_name}",          # "A. Abdedaiem"
                f"{first_initial}{last_name}",            # "AAbdedaiem"
                f"{last_name}, {first_initial}",          # "Abdedaiem, A"
                f"{last_name}, {first_initial}.",         # "Abdedaiem, A."
                f"{last_name} {first_initial}",           # "Abdedaiem A"
            ])
            
            # If there are middle names, try variations
            if len(name_parts) > 2:
                middle_parts = name_parts[1:-1]
                middle_initials = ''.join([part[0].upper() for part in middle_parts])
                variations.extend([
                    f"{first_initial} {middle_initials} {last_name}",     # "A M Abdedaiem"
                    f"{first_initial}. {middle_initials}. {last_name}",   # "A. M. Abdedaiem"
                ])
        
        # Remove duplicates while preserving order
        seen = set()
        unique_variations = []
        for variation in variations:
            if variation not in seen:
                seen.add(variation)
                unique_variations.append(variation)
        
        return unique_variations

    def get_google_scholar_publications_profile(self):
        """Scrape Google Scholar publications by searching and extracting results with author name"""
        publications = []
        
        try:
            # Step 1: Navigate to Google Scholar homepage
            homepage_url = "https://scholar.google.com/schhp?hl=en"
            self.status_updated.emit("Navigating to Google Scholar homepage...")
            
            fetch_home = homepage_url
            if self.use_zenrows and self.zenrows_apikey:
                fetch_home = f"https://api.zenrows.com/v1/?apikey={self.zenrows_apikey}&url={quote(homepage_url, safe='')}"
            # Try Oxylabs first if enabled
            used_oxylabs = False
            if getattr(self, 'use_oxylabs', False) and self.oxylabs_username and self.oxylabs_password:
                ox_html = self.fetch_html_via_oxylabs(homepage_url)
                if ox_html:
                    used_oxylabs = True
            if not used_oxylabs:
                response = self.session.get(fetch_home, timeout=15)
                # If ZenRows returns 422, retry direct homepage fetch
                if self.use_zenrows and hasattr(response, 'status_code') and response.status_code == 422:
                    self.status_updated.emit("ZenRows returned 422 on homepage; retrying direct fetch")
                    response = self.session.get(homepage_url, timeout=15)
                response.raise_for_status()
            
            # Step 2: Search for publications containing the author name
            self.status_updated.emit(f"Searching for publications by: {self.author_name}")
            
            # Generate name variations for better matching
            name_variations = self.generate_name_variations(self.author_name)
            
            # Use multiple search strategies to find publications
            search_strategies = []
            
            # Compute quoted variant using first initial and capitalized last name
            try:
                parts = self.author_name.strip().split()
                if len(parts) >= 2:
                    first_initial = parts[0][0].upper()
                    last_name = parts[-1].strip()
                    quoted_variant = f'{first_initial} {last_name[:1].upper()}{last_name[1:]}'
                else:
                    quoted_variant = self.author_name.strip().capitalize()
            except Exception:
                quoted_variant = self.author_name
            
            # Add strategies for each name variation
            for variation in name_variations:
                search_strategies.extend([
                    # Author-specific search
                    {
                        'url': 'https://scholar.google.com/scholar',
                        'params': {'q': f'author:"{variation}"', 'hl': 'en', 'as_sdt': '0,5'},
                        'description': f'Author-filtered search: {variation}'
                    },
                    # Quoted name search (first initial + capitalized last name)
                    {
                        'url': 'https://scholar.google.com/scholar',
                        'params': {'q': f'"{quoted_variant}"', 'hl': 'en', 'as_sdt': '0,5'},
                        'description': f'Quoted name search: {quoted_variant}'
                    }
                ])
            
            # Add simple search as fallback
            search_strategies.append({
                'url': 'https://scholar.google.com/scholar',
                'params': {'q': self.author_name, 'hl': 'en', 'as_sdt': '0,5'},
                'description': f'Simple name search: {self.author_name}'
            })
            
            all_publications = []
            
            # Limit strategies to avoid too many requests
            limited_strategies = search_strategies[:6]  # Use only first 6 strategies
            
            for i, strategy in enumerate(limited_strategies):
                self.status_updated.emit(f"Strategy {i+1}/{len(limited_strategies)}: {strategy['description']}")
                
                # Add initial delay before each strategy
                if i > 0:
                    initial_delay = random.uniform(3, 7)
                    self.status_updated.emit(f"Waiting {initial_delay:.1f} seconds before next strategy...")
                    time.sleep(initial_delay)
                
                # Search only first 2 pages to reduce requests
                for page in range(2):  # Search first 2 pages only
                    start_index = page * 10
                    params = strategy['params'].copy()
                    if start_index > 0:
                        params['start'] = start_index
                    
                    try:
                        # Build full URL and route via Oxylabs/ZenRows when enabled
                        full_url = requests.Request('GET', strategy['url'], params=params).prepare().url
                        fetch_url = full_url
                        if self.use_zenrows and self.zenrows_apikey:
                            # Avoid double-encoding by keeping '%' unencoded
                            encoded_url = quote(full_url, safe='%')
                            fetch_url = f"https://api.zenrows.com/v1/?apikey={self.zenrows_apikey}&url={encoded_url}"
                        
                        soup = None
                        # Try Oxylabs first when available
                        if getattr(self, 'use_oxylabs', False) and self.oxylabs_username and self.oxylabs_password:
                            ox_html = self.fetch_html_via_oxylabs(full_url)
                            if ox_html:
                                soup = BeautifulSoup(ox_html, 'html.parser')
                        
                        if soup is None:
                            search_response = self.session.get(fetch_url, timeout=20)
                            # If ZenRows returns 422, retry direct search URL
                            if self.use_zenrows and hasattr(search_response, 'status_code') and search_response.status_code == 422:
                                self.status_updated.emit("ZenRows returned 422 on search; retrying direct")
                                search_response = self.session.get(full_url, timeout=20)
                            search_response.raise_for_status()
                            soup = BeautifulSoup(search_response.content, 'html.parser')
                        
                        # Check for rate limiting using enhanced detection
                        if self.detect_captcha_or_verification(soup):
                            self.status_updated.emit("CAPTCHA detected in main search - switching to fallback")
                            raise requests.exceptions.HTTPError("429 Client Error: Too Many Requests")
                        
                        # Extract publications from search results
                        page_publications = self.extract_publications_from_search_results(soup)
                        
                        if not page_publications:
                            break  # No more results on this page
                        
                        all_publications.extend(page_publications)
                        self.status_updated.emit(f"Found {len(page_publications)} publications on page {page + 1}")
                        
                        # Longer delay between pages
                        if page < 1:  # Don't delay after last page
                            page_delay = random.uniform(2, 5)
                            time.sleep(page_delay)
                    
                    except requests.exceptions.HTTPError as e:
                        if "429" in str(e):
                            self.status_updated.emit(f"Rate limited on strategy {i+1}. Moving to fallback method.")
                            return self.get_google_scholar_publications_fallback()
                        else:
                            raise e
                
                if all_publications:
                    break  # If we found publications with this strategy, no need to try others
            
            # Filter publications to ensure they contain the author name
            filtered_publications = []
            author_name_parts = self.author_name.lower().split()
            
            for pub in all_publications:
                authors_text = pub.get('authors', '').lower()
                title_text = pub.get('title', '').lower()
                
                # Check if the author name appears in the authors field or title
                name_found = False
                if len(author_name_parts) >= 2:
                    # Check for first and last name
                    first_name = author_name_parts[0]
                    last_name = author_name_parts[-1]
                    if first_name in authors_text and last_name in authors_text:
                        name_found = True
                
                # Also check for abbreviated forms (e.g., "A Abdedaiem")
                if not name_found and len(author_name_parts) >= 2:
                    first_initial = author_name_parts[0][0].lower()
                    last_name = author_name_parts[-1].lower()
                    if f"{first_initial} {last_name}" in authors_text or f"{first_initial}. {last_name}" in authors_text:
                        name_found = True
                
                if name_found:
                    filtered_publications.append(pub)
            
            self.status_updated.emit(f"Found {len(filtered_publications)} publications matching author name")
            # Ensure author metrics and co-authors are displayed even in search mode
            try:
                self.status_updated.emit("Fetching author metrics from Scholar profile...")
                # This call emits metrics via metrics_updated internally
                _ = self.get_google_scholar_profile_scraping()
            except Exception as metrics_error:
                self.status_updated.emit(f"Could not fetch profile metrics: {str(metrics_error)}")
            return filtered_publications
            
        except Exception as e:
            self.status_updated.emit(f"Error in profile search: {str(e)}")
            return self.get_google_scholar_publications_fallback()
    
    def extract_publications_from_search_results(self, soup):
        """Extract publication information from Google Scholar search results with enhanced selectors"""
        publications = []
        
        # Check for CAPTCHA or verification page first
        if self.detect_captcha_or_verification(soup):
            self.status_updated.emit("CAPTCHA or verification page detected!")
            raise requests.exceptions.HTTPError("429 Client Error: Too Many Requests")
        
        # Multiple selectors for publication entries (based on real HTML structure)
        pub_selectors = [
            'div.gs_r.gs_or.gs_scl',  # Standard result container with all classes
            'div.gs_r.gs_scl',        # Alternative result container
            'div.gs_r',               # Basic result container
            'div[class*="gs_r"]'      # Any div with gs_r class
        ]
        
        pub_divs = []
        for selector in pub_selectors:
            pub_divs = soup.select(selector)
            if pub_divs:
                self.status_updated.emit(f"Found {len(pub_divs)} publications using selector: {selector}")
                break
        
        if not pub_divs:
            self.status_updated.emit("No publication entries found with any selector")
            return publications
        
        for div in pub_divs:
            try:
                pub_data = self.extract_publication_data_enhanced(div)
                if pub_data and pub_data.get('title'):
                    publications.append(pub_data)
                    
            except Exception as e:
                self.status_updated.emit(f"Error extracting publication: {str(e)}")
                continue  # Skip this publication if there's an error
        
        return publications
    
    def detect_captcha_or_verification(self, soup):
        """Detect CAPTCHA or verification pages based on HTML content"""
        # Check for common CAPTCHA indicators
        captcha_indicators = [
            'captcha',
            'verify',
            'robot',
            'unusual traffic',
            'automated queries',
            'gs_captcha',
            'recaptcha',
            'verify you are human',
            'sorry',
            'blocked'
        ]
        
        page_text = soup.get_text().lower()
        for indicator in captcha_indicators:
            if indicator in page_text:
                return True
        
        # Check for verification script (like in the HTML you provided)
        verification_scripts = soup.find_all('script')
        for script in verification_scripts:
            if script.string and 'verify' in script.string.lower():
                return True
        
        # Check for verification images
        verification_imgs = soup.find_all('img', src=re.compile(r'verify|captcha', re.I))
        if verification_imgs:
            return True
        
        return False
    
    def extract_publication_data_enhanced(self, result_div):
        """Enhanced publication data extraction with multiple fallback selectors"""
        try:
            pub_data = {}
            
            # Extract title with multiple fallback selectors
            title_selectors = [
                'h3.gs_rt a',           # Title link in h3 (most common)
                'h3.gs_rt',             # Title h3 element without link
                '.gs_rt a',             # Title class with link
                '.gs_rt',               # Title class without link
                'h3 a',                 # Any h3 with link
                'a[data-clk]',          # Link with data-clk attribute
                '.gs_a + h3 a',         # H3 after author info
                'div[class*="title"] a' # Any div with title class
            ]
            
            title_elem = None
            title_url = ''
            for selector in title_selectors:
                title_elem = result_div.select_one(selector)
                if title_elem:
                    if title_elem.name == 'a':
                        title_url = title_elem.get('href', '')
                    else:
                        # If it's not a link, try to find a link inside
                        link_elem = title_elem.find('a')
                        if link_elem:
                            title_url = link_elem.get('href', '')
                    break
            
            if title_elem:
                title_text = title_elem.get_text(strip=True)
                # Clean title text
                title_text = re.sub(r'\[.*?\]', '', title_text).strip()
                title_text = re.sub(r'\s+', ' ', title_text)  # Normalize whitespace
                pub_data['title'] = title_text
                pub_data['url'] = title_url
            
            # Extract authors and venue with improved parsing
            info_selectors = [
                '.gs_a',                # Standard author info (most common)
                'div.gs_a',             # Explicit div with gs_a class
                '.gs_gray',             # Gray text (alternative)
                'div[style*="color:#777"]', # Div with gray color
                '.gs_rt + div',         # Div after title
                'span[style*="color"]'  # Colored span (fallback)
            ]
            
            info_elem = None
            for selector in info_selectors:
                info_elem = result_div.select_one(selector)
                if info_elem:
                    break
            
            if info_elem:
                info_text = info_elem.get_text(strip=True)
                self.parse_author_venue_info(info_text, pub_data)
            
            # Extract citation count with multiple selectors
            cite_selectors = [
                'a[href*="cites"]',     # Citation link (most reliable)
                'a[href*="cluster"]',   # Cluster link with citations
                '.gs_fl a',             # Footer link
                'a:contains("Cited by")', # Link containing "Cited by"
                'div.gs_fl a'           # Footer div link
            ]
            
            cite_elem = None
            for selector in cite_selectors:
                if 'contains' in selector:
                    # Handle pseudo-selector manually
                    links = result_div.find_all('a')
                    for link in links:
                        if 'cited by' in link.get_text().lower():
                            cite_elem = link
                            break
                else:
                    cite_elem = result_div.select_one(selector)
                
                if cite_elem:
                    break
            
            if cite_elem:
                cite_text = cite_elem.get_text()
                cite_match = re.search(r'cited by (\d+)', cite_text.lower())
                if cite_match:
                    pub_data['citations'] = int(cite_match.group(1))
                else:
                    pub_data['citations'] = 0
            else:
                pub_data['citations'] = 0
            
            # Extract abstract/snippet with multiple selectors
            snippet_selectors = [
                '.gs_rs',               # Standard snippet (most common)
                'div.gs_rs',            # Explicit div with gs_rs class
                '.gs_a + div',          # Div after author info
                'span.gs_rs',           # Span snippet
                '.gs_gray + div',       # Div after gray text
                'div[class*="snippet"]' # Any div with snippet class
            ]
            
            snippet_elem = None
            for selector in snippet_selectors:
                snippet_elem = result_div.select_one(selector)
                if snippet_elem and snippet_elem.get_text(strip=True):
                    break
            
            if snippet_elem:
                abstract_text = snippet_elem.get_text(strip=True)
                # Clean abstract text
                abstract_text = re.sub(r'\s+', ' ', abstract_text)
                pub_data['abstract'] = abstract_text[:500]  # Limit length
            else:
                pub_data['abstract'] = ''
            
            # Set source
            pub_data['source'] = 'Google Scholar'
            
            return pub_data if pub_data.get('title') else None
            
        except Exception as e:
            self.status_updated.emit(f"Error extracting publication data: {str(e)}")
            return None
    
    def extract_publications_from_profile(self, soup):
        """Extract publications from Google Scholar author profile page"""
        publications = []
        
        try:
            # Look for publication entries in the profile
            pub_selectors = [
                'tr.gsc_a_tr',  # Standard publication row
                '.gsc_a_tr',    # Alternative selector
                'tr[class*="gsc_a"]'  # Any row with gsc_a class
            ]
            
            pub_rows = []
            for selector in pub_selectors:
                pub_rows = soup.select(selector)
                if pub_rows:
                    self.status_updated.emit(f"Found {len(pub_rows)} publications using selector: {selector}")
                    break
            
            for idx, row in enumerate(pub_rows):
                try:
                    # Extract title
                    title_elem = row.select_one('a.gsc_a_at, .gsc_a_at a, td.gsc_a_t a')
                    title = title_elem.text.strip() if title_elem else "Unknown Title"
                    
                    # Extract authors and venue info
                    authors_elem = row.select_one('.gsc_a_at + div, .gs_gray')
                    authors_venue = authors_elem.text.strip() if authors_elem else ""
                    
                    # Try to separate authors and venue
                    authors = ""
                    venue = ""
                    if authors_venue:
                        parts = authors_venue.split(' - ')
                        if len(parts) >= 2:
                            authors = parts[0].strip()
                            venue = parts[1].strip()
                        else:
                            authors = authors_venue
                    
                    # Extract year
                    year_elem = row.select_one('.gsc_a_y span, .gsc_a_y')
                    year = None
                    if year_elem and year_elem.text.strip().isdigit():
                        year = int(year_elem.text.strip())
                    
                    # Extract citations
                    citations_elem = row.select_one('.gsc_a_c a, .gsc_a_c')
                    citations = 0
                    if citations_elem and citations_elem.text.strip().isdigit():
                        citations = int(citations_elem.text.strip())
                    
                    # Filter by year if specified
                    if self.start_year and self.end_year and year:
                        if year < self.start_year or year > self.end_year:
                            continue
                    
                    # Check if author matches
                    if not self.is_author_match(authors, self.author_name):
                        continue
                    
                    pub_data = {
                        'title': title,
                        'authors': authors,
                        'venue': venue,
                        'year': year,
                        'citations': citations,
                        'source': 'Google Scholar Profile'
                    }
                    
                    publications.append(pub_data)
                    self.status_updated.emit(f"Found: {title[:50]}...")
                    
                except Exception as e:
                    self.status_updated.emit(f"Error extracting publication {idx}: {str(e)}")
                    continue
                
                self.progress_updated.emit(int((idx + 1) / len(pub_rows) * 80))
                self.random_delay(0.2, 0.5)  # Shorter delay for profile scraping
        
        except Exception as e:
            self.status_updated.emit(f"Error extracting publications from profile: {str(e)}")
        
        return publications

    def get_google_scholar_publications_fallback(self):
        """Fallback method - original Google Scholar scraping approach"""
        publications = []
        
        try:
            # Multiple search strategies with quoted initial-last variant
            try:
                name_parts = self.author_name.strip().split()
                if len(name_parts) >= 2:
                    first_initial = name_parts[0][0].upper()
                    ln = name_parts[-1].strip()
                    quoted_variant = f'{first_initial} {ln[:1].upper()}{ln[1:]}'
                else:
                    quoted_variant = self.author_name.strip().capitalize()
            except Exception:
                quoted_variant = self.author_name
            search_strategies = [
                f'author:"{self.author_name}"',
                f'"{quoted_variant}"',
                self.author_name.replace(' ', '+')
            ]
            
            headers = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36',
                'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
                'Accept-Language': 'en-US,en;q=0.5',
                'Accept-Encoding': 'gzip, deflate',
                'Connection': 'keep-alive',
                'Upgrade-Insecure-Requests': '1',
            }
            
            for i, query in enumerate(search_strategies):
                max_retries = 3
                retry_attempt = 0
                
                while retry_attempt < max_retries:
                    try:
                        if retry_attempt > 0:
                            self.status_updated.emit(f"Retrying strategy {i+1}/3 (attempt {retry_attempt + 1}): {query}")
                        else:
                            self.status_updated.emit(f"Trying Google Scholar strategy {i+1}/3: {query}")
                        
                        # Refresh session and headers for each retry
                        if retry_attempt > 0:
                            self.setup_session()
                        
                        # Build URL with improved parameters
                        params = {
                            'q': query,
                            'hl': 'en',
                            'as_sdt': '0,5',  # Include patents and citations
                            'as_vis': '1',    # Include citations
                            'scisbd': '1'     # Sort by date
                        }
                        
                        if self.start_year and self.end_year:
                            params['as_ylo'] = str(self.start_year)
                            params['as_yhi'] = str(self.end_year)
                        
                        url = "https://scholar.google.com/scholar"
                        
                        # Add longer timeout for retries
                        timeout = 15 + (retry_attempt * 5)
                        # Build full URL and route via ZenRows when enabled
                        full_url = requests.Request('GET', url, params=params).prepare().url
                        fetch_url = full_url
                        if self.use_zenrows and self.zenrows_apikey:
                            # Avoid double-encoding by keeping '%' unencoded
                            encoded_url = quote(full_url, safe='%')
                            fetch_url = f"https://api.zenrows.com/v1/?apikey={self.zenrows_apikey}&url={encoded_url}"
                        soup = None
                        # Try Oxylabs first when available
                        if getattr(self, 'use_oxylabs', False) and self.oxylabs_username and self.oxylabs_password:
                            ox_html = self.fetch_html_via_oxylabs(full_url)
                            if ox_html:
                                soup = BeautifulSoup(ox_html, 'html.parser')
                        
                        if soup is None:
                            response = self.session.get(fetch_url, timeout=timeout)
                            # If ZenRows returns 422, retry direct search URL
                            if self.use_zenrows and hasattr(response, 'status_code') and response.status_code == 422:
                                self.status_updated.emit("ZenRows returned 422 on fallback search; retrying direct")
                                response = self.session.get(full_url, timeout=timeout)
                            response.raise_for_status()
                            
                            soup = BeautifulSoup(response.content, 'html.parser')
                            
                            # Check if we're being blocked
                            if "sorry" in response.url.lower() or "captcha" in response.text.lower():
                                raise requests.exceptions.HTTPError("429 Client Error: Too Many Requests")
                        
                        # Multiple selectors for finding publication results
                        result_selectors = [
                            'div.gs_r.gs_or.gs_scl',  # Standard result container
                            'div.gs_ri',              # Result item
                            'div[data-lid]',          # Results with data-lid attribute
                            'div.gs_r',               # Basic result container
                            '.gs_or_ggsm'             # Alternative result container
                        ]
                        
                        results = []
                        for selector in result_selectors:
                            results = soup.select(selector)
                            if results:
                                self.status_updated.emit(f"Found {len(results)} results using selector: {selector}")
                                break
                        
                        if not results:
                            self.status_updated.emit("No results found with any selector")
                            break  # Break retry loop, try next strategy
                        
                        # Process each result
                        for idx, result_div in enumerate(results[:20]):  # Limit to first 20 results
                            try:
                                pub_data = self.extract_publication_data_improved(result_div)
                                
                                if pub_data and self.is_author_match(pub_data.get('authors', ''), self.author_name):
                                    # Check year filter
                                    pub_year = pub_data.get('year')
                                    if self.start_year and self.end_year:
                                        if pub_year and (pub_year < self.start_year or pub_year > self.end_year):
                                            continue
                                    
                                    publications.append(pub_data)
                                    self.status_updated.emit(f"Found: {pub_data.get('title', 'Unknown')[:50]}...")
                            
                            except Exception as e:
                                self.status_updated.emit(f"Error extracting publication {idx}: {str(e)}")
                                continue
                            
                            self.progress_updated.emit(int((idx + 1) / len(results) * 50))
                            self.random_delay(0.5, 1.5)
                        
                        if publications:
                            break  # Break retry loop if we found publications
                        else:
                            break  # Break retry loop, try next strategy
                            
                    except requests.exceptions.HTTPError as e:
                        if "429" in str(e) or "Too Many Requests" in str(e):
                            retry_attempt += 1
                            if retry_attempt < max_retries:
                                backoff_delay = self.exponential_backoff(retry_attempt)
                                self.status_updated.emit(f"Rate limited. Waiting {backoff_delay:.1f} seconds before retry...")
                                time.sleep(backoff_delay)
                                continue
                            else:
                                self.status_updated.emit(f"Max retries reached for strategy {i+1}. Moving to next strategy.")
                                break
                        else:
                            self.status_updated.emit(f"HTTP error for strategy {i+1}: {str(e)}")
                            break
                    except requests.RequestException as e:
                        self.status_updated.emit(f"Request error for strategy {i+1}: {str(e)}")
                        break
                
                if publications:
                    break  # If we found publications, no need to try other strategies
                
                # Longer delay between strategies
                self.random_delay(5, 8)
            
            self.status_updated.emit(f"Total publications found: {len(publications)}")
            return publications
            
        except Exception as e:
            self.error_occurred.emit(f"Google Scholar scraping error: {str(e)}")
            return []

    def extract_publication_data_improved(self, result_div):
        """Extract publication data with improved selectors and error handling"""
        try:
            pub_data = {}
            
            # Extract title with multiple fallback selectors
            title_selectors = [
                'h3.gs_rt a',           # Title link in h3
                'h3.gs_rt',             # Title h3 element
                'h3 a',                 # Any h3 with link
                'a[data-clk]',          # Link with data-clk attribute
                '.gs_rt a',             # Title class with link
                '.gs_rt'                # Title class
            ]
            
            title_elem = None
            for selector in title_selectors:
                title_elem = result_div.select_one(selector)
                if title_elem:
                    break
            
            if title_elem:
                title_text = title_elem.get_text(strip=True)
                # Clean title text
                title_text = re.sub(r'\[.*?\]', '', title_text).strip()
                title_text = re.sub(r'\s+', ' ', title_text)  # Normalize whitespace
                pub_data['title'] = title_text
            
            # Extract authors and venue with improved parsing
            info_selectors = [
                '.gs_a',                # Standard author info
                '.gs_gray',             # Gray text (alternative)
                'div[style*="color"]'   # Colored div (fallback)
            ]
            
            info_elem = None
            for selector in info_selectors:
                info_elem = result_div.select_one(selector)
                if info_elem:
                    break
            
            if info_elem:
                info_text = info_elem.get_text(strip=True)
                self.parse_author_venue_info(info_text, pub_data)
            
            # Extract citation count with multiple selectors
            cite_selectors = [
                'a[href*="cites"]',     # Citation link
                'a:contains("Cited by")', # Link containing "Cited by"
                '.gs_fl a'              # Footer link
            ]
            
            cite_elem = None
            for selector in cite_selectors:
                if 'contains' in selector:
                    # Handle pseudo-selector manually
                    links = result_div.find_all('a')
                    for link in links:
                        if 'cited by' in link.get_text().lower():
                            cite_elem = link
                            break
                else:
                    cite_elem = result_div.select_one(selector)
                
                if cite_elem:
                    break
            
            if cite_elem:
                cite_text = cite_elem.get_text()
                cite_match = re.search(r'cited by (\d+)', cite_text.lower())
                if cite_match:
                    pub_data['citations'] = int(cite_match.group(1))
                else:
                    pub_data['citations'] = 0
            else:
                pub_data['citations'] = 0
            
            # Extract abstract/snippet with multiple selectors
            snippet_selectors = [
                '.gs_rs',               # Standard snippet
                '.gs_a + div',          # Div after author info
                'span.gs_rs'            # Span snippet
            ]
            
            snippet_elem = None
            for selector in snippet_selectors:
                snippet_elem = result_div.select_one(selector)
                if snippet_elem:
                    break
            
            if snippet_elem:
                abstract_text = snippet_elem.get_text(strip=True)
                # Clean abstract text
                abstract_text = re.sub(r'\s+', ' ', abstract_text)
                pub_data['abstract'] = abstract_text[:500]  # Limit length
            else:
                pub_data['abstract'] = ''
            
            # Set source
            pub_data['source'] = 'Google Scholar'
            
            return pub_data if pub_data.get('title') else None
            
        except Exception as e:
            self.status_updated.emit(f"Error extracting publication data: {str(e)}")
            return None

    def parse_author_venue_info(self, info_text, pub_data):
        """Parse author and venue information from Google Scholar info text"""
        try:
            # Split by common separators
            parts = []
            
            # Try different splitting strategies
            if ' - ' in info_text:
                parts = [part.strip() for part in info_text.split(' - ')]
            elif ' … ' in info_text:
                parts = [part.strip() for part in info_text.split(' … ')]
            elif ', ' in info_text and len(info_text.split(', ')) <= 4:
                parts = [part.strip() for part in info_text.split(', ')]
            else:
                parts = [info_text.strip()]
            
            if len(parts) >= 1:
                # First part is usually authors
                authors = parts[0]
                # Clean author names
                authors = re.sub(r'\s+', ' ', authors)
                pub_data['authors'] = authors
            
            if len(parts) >= 2:
                # Second part usually contains venue and year
                venue_year = parts[1]
                
                # Extract year using regex (look for 4-digit year)
                year_match = re.search(r'\b(19|20)\d{2}\b', venue_year)
                if year_match:
                    pub_data['year'] = int(year_match.group())
                    # Remove year from venue
                    venue = re.sub(r'\b(19|20)\d{2}\b', '', venue_year).strip(' ,-')
                    venue = re.sub(r'\s+', ' ', venue).strip()
                    if venue:
                        pub_data['venue'] = venue
                else:
                    # No year found, treat as venue
                    venue = re.sub(r'\s+', ' ', venue_year).strip()
                    if venue:
                        pub_data['venue'] = venue
                    pub_data['year'] = None
            
            # If we have more parts, try to extract additional info
            if len(parts) >= 3:
                # Third part might be publisher or additional venue info
                additional_info = parts[2].strip()
                if additional_info and not pub_data.get('venue'):
                    pub_data['venue'] = additional_info
                elif additional_info and pub_data.get('venue'):
                    pub_data['venue'] += f" - {additional_info}"
                    
        except Exception as e:
            self.status_updated.emit(f"Error parsing author/venue info: {str(e)}")

    def is_author_match(self, authors_text, target_author):
        """Check if the target author is in the authors list with precise matching"""
        if not authors_text or not target_author:
            return True  # If we can't verify, include it
        
        # Normalize text for comparison
        authors_lower = authors_text.lower()
        target_lower = target_author.lower()
        
        # Split target author into parts
        target_parts = target_lower.split()
        if len(target_parts) < 2:
            return False  # Need at least first and last name
        
        first_name = target_parts[0]
        last_name = target_parts[-1]
        first_initial = first_name[0]
        
        # Method 1: Exact full name match
        if target_lower in authors_lower:
            return True
        
        # Method 2: Check for initials + last name pattern (PRECISE)
        # Only match if we find the exact pattern with proper word boundaries
        import re
        
        # Pattern 1: "First Initial Last Name" (e.g., "A Abdedaiem" for "Amin Abdedaiem")
        pattern1 = rf'\b{re.escape(first_initial)}\s+{re.escape(last_name)}\b'
        if re.search(pattern1, authors_lower):
            return True
        
        # Pattern 2: "First Initial. Last Name" (e.g., "A. Abdedaiem")
        pattern2 = rf'\b{re.escape(first_initial)}\.\s*{re.escape(last_name)}\b'
        if re.search(pattern2, authors_lower):
            return True
        
        # Pattern 3: "Last Name, First Initial" (e.g., "Abdedaiem, A")
        pattern3 = rf'\b{re.escape(last_name)},\s*{re.escape(first_initial)}\b'
        if re.search(pattern3, authors_lower):
            return True
        
        # Pattern 4: "Last Name, First Initial." (e.g., "Abdedaiem, A.")
        pattern4 = rf'\b{re.escape(last_name)},\s*{re.escape(first_initial)}\.\b'
        if re.search(pattern4, authors_lower):
            return True
        
        # Method 3: Full first name + last name with word boundaries
        pattern5 = rf'\b{re.escape(first_name)}\s+{re.escape(last_name)}\b'
        if re.search(pattern5, authors_lower):
            return True
        
        return False

    def get_arxiv_publications(self):
        """Scrape arXiv publications using their API"""
        publications = []
        
        try:
            # arXiv API endpoint
            base_url = "http://export.arxiv.org/api/query"
            
            # Build search query
            search_terms = []
            if self.author_name:
                # Split name and search for each part
                name_parts = self.author_name.split()
                for part in name_parts:
                    if len(part) > 1:  # Skip initials
                        search_terms.append(f'au:"{part}"')
            
            if not search_terms:
                return publications
            
            query = ' AND '.join(search_terms)
            
            params = {
                'search_query': query,
                'start': 0,
                'max_results': 50,
                'sortBy': 'submittedDate',
                'sortOrder': 'descending'
            }
            
            self.status_updated.emit(f"Searching arXiv: {query}")
            
            response = self.session.get(base_url, params=params, timeout=15)
            response.raise_for_status()
            
            # Parse XML response
            soup = BeautifulSoup(response.content, 'xml')
            entries = soup.find_all('entry')
            
            self.status_updated.emit(f"Found {len(entries)} arXiv entries")
            
            for idx, entry in enumerate(entries):
                try:
                    pub_data = {}
                    
                    # Extract title
                    title_elem = entry.find('title')
                    if title_elem:
                        pub_data['title'] = title_elem.get_text(strip=True)
                    
                    # Extract authors
                    authors = []
                    for author in entry.find_all('author'):
                        name_elem = author.find('name')
                        if name_elem:
                            authors.append(name_elem.get_text(strip=True))
                    pub_data['authors'] = ', '.join(authors)
                    
                    # Extract publication date
                    published_elem = entry.find('published')
                    if published_elem:
                        pub_date = published_elem.get_text(strip=True)
                        year_match = re.search(r'(\d{4})', pub_date)
                        if year_match:
                            year = int(year_match.group(1))
                            # Filter by year range if specified
                            if self.year_range and (year < self.year_range[0] or year > self.year_range[1]):
                                continue
                            pub_data['year'] = year
                    
                    # Extract abstract
                    summary_elem = entry.find('summary')
                    if summary_elem:
                        pub_data['abstract'] = summary_elem.get_text(strip=True)
                    
                    # Extract categories as venue
                    categories = []
                    for category in entry.find_all('category'):
                        term = category.get('term')
                        if term:
                            categories.append(term)
                    pub_data['venue'] = 'arXiv: ' + ', '.join(categories[:3])  # Limit categories
                    
                    pub_data['source'] = 'arXiv'
                    pub_data['citations'] = 0  # arXiv doesn't provide citation counts
                    
                    if self.is_author_match(pub_data.get('authors', ''), self.author_name):
                        publications.append(pub_data)
                        self.status_updated.emit(f"Found arXiv paper: {pub_data.get('title', 'Unknown')[:50]}...")
                    
                except Exception as e:
                    self.status_updated.emit(f"Error processing arXiv entry {idx}: {str(e)}")
                    continue
                
                self.progress_updated.emit(int((idx + 1) / len(entries) * 50) + 50)
                self.random_delay(0.1, 0.3)
            
            return publications
            
        except Exception as e:
            self.error_occurred.emit(f"arXiv scraping error: {str(e)}")
            return []

    def get_serpapi_publications(self):
        """Search for publications using Serper API Scholar endpoint with comprehensive error handling"""
        publications = []
        max_retries = 3
        
        try:
            import http.client
            import json
            
            self.status_updated.emit("Starting Serper API Scholar search...")
            
            # Generate name variations for better search results
            name_variations = self.generate_name_variations(self.author_name)
            
            # Use the full name and variations for scholar-specific searches
            search_queries = []
            
            # Primary search with full name
            search_queries.append(self.author_name)
            
            # Add name variations for better coverage
            for variation in name_variations[:2]:  # Limit to first 2 variations
                if variation != self.author_name:
                    search_queries.append(variation)
            
            # Compute quoted variant using first initial + capitalized last name
            try:
                parts = self.author_name.strip().split()
                if len(parts) >= 2:
                    first_initial = parts[0][0].upper()
                    ln = parts[-1].strip()
                    quoted_variant = f'{first_initial} {ln[:1].upper()}{ln[1:]}'
                else:
                    quoted_variant = self.author_name.strip().capitalize()
            except Exception:
                quoted_variant = self.author_name
            
            # Add author-specific searches
            search_queries.extend([
                f'author:"{self.author_name}"',
                f'"{quoted_variant}" publications'
            ])
            
            # Limit to first 5 queries to avoid rate limits
            search_queries = search_queries[:5]
            
            for i, query in enumerate(search_queries):
                self.status_updated.emit(f"Serper Scholar API search {i+1}/{len(search_queries)}: {query}")
                
                # Retry mechanism for each query
                for retry in range(max_retries):
                    conn = None
                    try:
                        # Create new connection for each request
                        conn = http.client.HTTPSConnection("google.serper.dev", timeout=30)
                        
                        headers = {
                            'X-API-KEY': 'cfa83b9d3263f51e2bf9223a8bbe38f806e73687',
                            'Content-Type': 'application/json'
                        }
                        
                        # Use the /scholar endpoint as requested
                        payload = json.dumps({
                            "q": query,  # Use the full researcher name
                            "gl": "us",  # Geographic location
                            "num": 20    # Number of results
                        })
                        
                        conn.request("POST", "/scholar", payload, headers)
                        res = conn.getresponse()
                        data = res.read()
                        
                        if res.status == 200:
                            try:
                                response_data = json.loads(data.decode("utf-8"))
                                
                                # Check for API errors in response
                                if 'error' in response_data:
                                    self.status_updated.emit(f"Serper Scholar API error: {response_data['error']}")
                                    break
                                
                                # Extract scholar results from the /scholar endpoint
                                scholar_results = response_data.get('organic', [])
                                
                                # Process scholar results
                                for result in scholar_results:
                                     try:
                                         pub_data = self.extract_serpapi_scholar_data(result, 'Serper Scholar API')
                                         if pub_data:
                                             # Use improved author matching that handles initials and name variations
                                             if self.is_author_match(pub_data.get('authors', ''), self.author_name):
                                                 publications.append(pub_data)
                                                 self.status_updated.emit(f"✓ Added publication: {pub_data.get('title', 'Unknown')[:50]}...")
                                             else:
                                                 self.status_updated.emit(f"✗ Author mismatch - Skipped: {pub_data.get('title', 'Unknown')[:50]}...")
                                     except Exception as extract_error:
                                         self.status_updated.emit(f"Error extracting scholar result: {str(extract_error)}")
                                         continue
                                
                                self.status_updated.emit(f"Found {len(scholar_results)} scholar results from query {i+1}")
                                break  # Success, exit retry loop
                                
                            except json.JSONDecodeError as json_error:
                                self.status_updated.emit(f"JSON decode error: {str(json_error)}")
                                if retry < max_retries - 1:
                                    self.status_updated.emit(f"Retrying query {i+1} (attempt {retry + 2}/{max_retries})")
                                    time.sleep(2 ** retry)  # Exponential backoff
                                    continue
                                else:
                                    break
                                    
                        elif res.status == 429:  # Rate limit
                            self.status_updated.emit(f"Rate limit hit. Waiting before retry...")
                            if retry < max_retries - 1:
                                time.sleep(5 * (retry + 1))  # Longer wait for rate limits
                                continue
                            else:
                                self.status_updated.emit(f"Rate limit exceeded for query {i+1}")
                                break
                                
                        elif res.status == 401:  # Unauthorized
                            self.status_updated.emit(f"API key error: Unauthorized (401)")
                            return publications  # Stop all queries if API key is invalid
                            
                        else:
                            self.status_updated.emit(f"Serper Scholar API HTTP error: {res.status}")
                            if retry < max_retries - 1:
                                self.status_updated.emit(f"Retrying query {i+1} (attempt {retry + 2}/{max_retries})")
                                time.sleep(2 ** retry)
                                continue
                            else:
                                break
                                
                    except (http.client.HTTPException, ConnectionError, TimeoutError) as conn_error:
                        self.status_updated.emit(f"Connection error in query {i+1}: {str(conn_error)}")
                        if retry < max_retries - 1:
                            self.status_updated.emit(f"Retrying query {i+1} (attempt {retry + 2}/{max_retries})")
                            time.sleep(2 ** retry)
                            continue
                        else:
                            break
                            
                    except Exception as e:
                        self.status_updated.emit(f"Unexpected error in query {i+1}: {str(e)}")
                        if retry < max_retries - 1:
                            time.sleep(2 ** retry)
                            continue
                        else:
                            break
                            
                    finally:
                        if conn:
                            try:
                                conn.close()
                            except:
                                pass
                
                # Add delay between different queries
                if i < len(search_queries) - 1:
                    time.sleep(random.uniform(2, 4))
            
            # Remove duplicates based on title similarity
            self.status_updated.emit(f"Serper Scholar API: Found {len(publications)} total publications before deduplication")
            unique_publications = self.remove_duplicate_publications(publications)
            
            self.status_updated.emit(f"Serper Scholar API search completed. Found {len(unique_publications)} unique publications")
            return unique_publications
            
        except ImportError as import_error:
            self.error_occurred.emit(f"Import error: {str(import_error)}")
            return []
            
        except Exception as e:
            self.error_occurred.emit(f"Serper Scholar API critical error: {str(e)}")
            # Fallback to Google Scholar if Serper API fails completely
            self.status_updated.emit("Serper Scholar API failed, falling back to Google Scholar...")
            try:
                return self.get_google_scholar_publications_profile()
            except Exception as fallback_error:
                self.error_occurred.emit(f"Fallback to Google Scholar also failed: {str(fallback_error)}")
                return []

    def is_academic_result(self, result):
        """Check if a search result is likely an academic publication"""
        title = result.get('title', '').lower()
        snippet = result.get('snippet', '').lower()
        link = result.get('link', '').lower()
        
        # Academic indicators
        academic_keywords = [
            'scholar.google', 'researchgate', 'ieee', 'acm', 'springer', 'elsevier',
            'arxiv', 'pubmed', 'doi.org', 'journal', 'conference', 'proceedings',
            'research', 'study', 'analysis', 'paper', 'article', 'publication'
        ]
        
        # Check if any academic keywords are present
        text_to_check = f"{title} {snippet} {link}"
        return any(keyword in text_to_check for keyword in academic_keywords)

    def extract_serpapi_publication_data(self, result, source):
        """Extract publication data from SerpAPI organic results"""
        try:
            title = result.get('title', '').strip()
            snippet = result.get('snippet', '').strip()
            link = result.get('link', '')
            
            if not title:
                return None
            
            # Extract year from title or snippet
            year_match = re.search(r'\b(19|20)\d{2}\b', f"{title} {snippet}")
            year = year_match.group() if year_match else ''
            
            # Try to extract authors from snippet
            authors = self.extract_authors_from_text(snippet)
            
            # Extract venue information
            venue = self.extract_venue_from_text(snippet)
            
            return {
                'title': title[:500],  # Limit title length
                'authors': authors,
                'venue': venue,
                'year': year,
                'citations': '',  # Not available in organic results
                'abstract': snippet[:500] if snippet else '',
                'source': source,
                'url': link
            }
            
        except Exception as e:
            self.status_updated.emit(f"Error extracting SerpAPI data: {str(e)}")
            return None

    def extract_serpapi_scholar_data(self, result, source):
        """Extract publication data from Serper Scholar API results"""
        try:
            title = result.get('title', '').strip()
            snippet = result.get('snippet', '').strip()
            link = result.get('link', '')
            year = result.get('year', '')
            
            # Extract citation count from citedBy field
            citations = result.get('citedBy', '')
            if citations:
                # citedBy might be a number or string like "Cited by 3"
                if isinstance(citations, (int, float)):
                    citations = str(int(citations))
                else:
                    # Extract number from "Cited by X" format
                    citation_match = re.search(r'(\d+)', str(citations))
                    citations = citation_match.group(1) if citation_match else '0'
            else:
                citations = '0'
            
            # Extract authors and venue from publicationInfo
            publication_info = result.get('publicationInfo', '')
            authors = ''
            venue = ''
            
            if publication_info:
                # Parse publication info: "A Abdedaiem, AH Dahou, MA Cheragui… - Procedia Computer …, 2024 - Elsevier"
                # Pattern: Authors - Venue, Year - Publisher
                
                # Split by ' - ' to separate components
                parts = publication_info.split(' - ')
                
                if len(parts) >= 1:
                    # First part contains authors
                    authors_part = parts[0].strip()
                    # Clean up authors (remove ellipsis and extra spaces)
                    authors = re.sub(r'[…\.]+$', '', authors_part).strip()
                    
                if len(parts) >= 2:
                    # Second part contains venue and possibly year
                    venue_part = parts[1].strip()
                    
                    # Remove year from venue if it's at the end
                    venue_cleaned = re.sub(r',?\s*\d{4}\s*$', '', venue_part).strip()
                    venue = venue_cleaned
                    
                    # If there's a third part, it might be the publisher
                    if len(parts) >= 3:
                        publisher = parts[2].strip()
                        if venue and publisher:
                            venue = f"{venue} - {publisher}"
                        elif publisher:
                            venue = publisher
            
            # Fallback author extraction from snippet if no authors found
            if not authors and snippet:
                authors = self.extract_authors_from_snippet(snippet)
            
            # Fallback venue extraction from snippet if no venue found
            if not venue and snippet:
                venue = self.extract_venue_from_snippet(snippet)
            
            if not title:
                return None
            
            return {
                'title': title[:500],
                'authors': authors[:300] if authors else '',
                'venue': venue[:200] if venue else '',
                'year': str(year) if year else '',
                'citations': citations,
                'abstract': snippet[:500] if snippet else '',
                'source': source,
                'url': link
            }
            
        except Exception as e:
            self.status_updated.emit(f"Error extracting Serper Scholar data: {str(e)}")
            return None

    def extract_authors_from_snippet(self, snippet):
        """Extract author names from snippet text using patterns"""
        if not snippet:
            return ''
        
        # Common patterns for author extraction from snippets
        patterns = [
            r'by\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)*(?:\s*,\s*[A-Z][a-z]+(?:\s+[A-Z][a-z]+)*)*)',
            r'([A-Z][a-z]+(?:\s+[A-Z]\.?\s*[A-Z][a-z]+)*(?:\s*,\s*[A-Z][a-z]+(?:\s+[A-Z]\.?\s*[A-Z][a-z]+)*)*)',
            r'Authors?:\s*([^.]+)',
            r'([A-Z]\s*[A-Z][a-z]+(?:\s*,\s*[A-Z]\s*[A-Z][a-z]+)*)',  # Initials + Last names
        ]
        
        for pattern in patterns:
            match = re.search(pattern, snippet)
            if match:
                authors = match.group(1).strip()
                # Clean up and limit length
                authors = re.sub(r'\s+', ' ', authors)  # Normalize spaces
                return authors[:200]  # Limit length
        
        return ''

    def extract_venue_from_snippet(self, snippet):
        """Extract venue information from snippet text"""
        if not snippet:
            return ''
        
        # Look for journal/conference patterns in snippet
        venue_patterns = [
            r'(?:in|published in|from)\s+([^,.\n]+(?:journal|conference|proceedings|symposium|workshop)[^,.\n]*)',
            r'([A-Z][^,.\n]*(?:Journal|Conference|Proceedings|Symposium|Workshop)[^,.\n]*)',
            r'(?:in|from)\s+([A-Z][^,.\n]{10,50})',  # Generic venue pattern
        ]
        
        for pattern in venue_patterns:
            match = re.search(pattern, snippet, re.IGNORECASE)
            if match:
                venue = match.group(1).strip()
                # Clean up venue name
                venue = re.sub(r'\s+', ' ', venue)  # Normalize spaces
                venue = re.sub(r'[^\w\s\-&]', '', venue)  # Remove special chars except hyphens and ampersands
                return venue[:150]  # Limit length
        
        return ''

    def extract_authors_from_text(self, text):
        """Extract author names from text using patterns (legacy method)"""
        if not text:
            return ''
        
        # Common patterns for author extraction
        patterns = [
            r'by\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)*(?:\s*,\s*[A-Z][a-z]+(?:\s+[A-Z][a-z]+)*)*)',
            r'([A-Z][a-z]+(?:\s+[A-Z]\.?\s*[A-Z][a-z]+)*(?:\s*,\s*[A-Z][a-z]+(?:\s+[A-Z]\.?\s*[A-Z][a-z]+)*)*)',
            r'Authors?:\s*([^.]+)',
        ]
        
        for pattern in patterns:
            match = re.search(pattern, text)
            if match:
                return match.group(1).strip()
        
        return ''

    def extract_venue_from_text(self, text):
        """Extract venue information from text"""
        if not text:
            return ''
        
        # Look for journal/conference patterns
        venue_patterns = [
            r'(?:in|published in|from)\s+([^,.\n]+(?:journal|conference|proceedings|symposium|workshop)[^,.\n]*)',
            r'([A-Z][^,.\n]*(?:Journal|Conference|Proceedings|Symposium|Workshop)[^,.\n]*)',
        ]
        
        for pattern in venue_patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                return match.group(1).strip()
        
        return ''

    def remove_duplicate_publications(self, publications):
        """Remove duplicate publications, preferring Google Scholar sources when duplicates exist"""
        if not publications:
            return publications

        def norm_title(t):
            t = (t or '').lower().strip()
            t = re.sub(r'[^\w\s]', '', t)
            return ' '.join(t.split())

        def parse_int(val, default=0):
            try:
                if isinstance(val, int):
                    return val
                s = str(val or '').strip()
                if not s:
                    return default
                digits = re.findall(r"\d+", s)
                return int(digits[0]) if digits else default
            except Exception:
                return default

        def source_priority(src):
            s = (src or '').lower()
            # Highest priority to direct Google Scholar
            if 'google scholar profile' in s:
                return 100
            if 'google scholar' in s and 'profile' not in s:
                return 90
            # Treat browser-scraped Scholar as high priority too
            if 'browser' in s and 'scholar' in s:
                return 85
            # Serper Scholar API (still lower than direct Scholar)
            if 'serper scholar api' in s:
                return 70
            # Other academic sources
            if 'arxiv' in s:
                return 60
            if 'serper api' in s:
                return 50
            return 0

        best_by_title = {}

        for pub in publications:
            key = norm_title(pub.get('title', ''))
            if not key:
                continue

            current = best_by_title.get(key)
            if not current:
                best_by_title[key] = pub
                continue

            # Compare priority
            p_new = source_priority(pub.get('source'))
            p_cur = source_priority(current.get('source'))
            if p_new != p_cur:
                # Always keep Google Scholar over elsewhere
                if p_new > p_cur:
                    best_by_title[key] = pub
                continue

            # Same priority: prefer higher citations, then newer year
            c_new = parse_int(pub.get('citations'), 0)
            c_cur = parse_int(current.get('citations'), 0)
            if c_new != c_cur:
                if c_new > c_cur:
                    best_by_title[key] = pub
                continue

            y_new = parse_int(pub.get('year'), -1)
            y_cur = parse_int(current.get('year'), -1)
            if y_new > y_cur:
                best_by_title[key] = pub

        return list(best_by_title.values())

    def get_google_scholar_profile_scraping(self):
        """
        Search Google for 'person name + google scholar', open first result,
        and scrape comprehensive profile data including publications and metrics
        """
        try:
            self.status_updated.emit(f"Searching Google for {self.author_name} Google Scholar profile...")
            
            # Search Google for the person's name + "google scholar"
            search_query = f"{self.author_name} google scholar"
            google_search_url = f"https://www.google.com/search?q={quote(search_query)}"
            
            fetch_url = google_search_url
            if self.use_zenrows and self.zenrows_apikey:
                # Avoid double-encoding by keeping '%' unencoded
                encoded_url = quote(google_search_url, safe='%')
                fetch_url = f"https://api.zenrows.com/v1/?apikey={self.zenrows_apikey}&url={encoded_url}"
            response = self.session.get(fetch_url, timeout=30)
            # If ZenRows returns 422, retry direct Google search
            if self.use_zenrows and hasattr(response, 'status_code') and response.status_code == 422:
                self.status_updated.emit("ZenRows returned 422 on Google search; retrying direct")
                response = self.session.get(google_search_url, timeout=30)
            response.raise_for_status()
            
            soup = BeautifulSoup(response.content, 'html.parser')
            
            # Find the first Google Scholar result
            scholar_url = None
            search_results = soup.find_all('div', class_='g')
            
            for result in search_results:
                link_elem = result.find('a', href=True)
                if link_elem and 'scholar.google.com/citations' in link_elem['href']:
                    scholar_url = link_elem['href']
                    break
            
            if not scholar_url:
                self.status_updated.emit("No Google Scholar profile found in search results")
                return []
            
            self.status_updated.emit(f"Found Google Scholar profile: {scholar_url}")
            self.random_delay(2, 4)
            
            # Scrape the Google Scholar profile
            return self.scrape_complete_scholar_profile(scholar_url)
            
        except Exception as e:
            self.status_updated.emit(f"Error in Google Scholar profile search: {str(e)}")
            return []

    def scrape_complete_scholar_profile(self, profile_url):
        """
        Scrape comprehensive data from a Google Scholar profile including:
        - Publications with full details
        - Profile metrics (h-index, total citations, domain)
        """
        try:
            self.status_updated.emit("Scraping complete Google Scholar profile...")
            
            fetch_url = profile_url
            if self.use_zenrows and self.zenrows_apikey:
                # Avoid double-encoding by keeping '%' unencoded
                encoded_url = quote(profile_url, safe='%')
                fetch_url = f"https://api.zenrows.com/v1/?apikey={self.zenrows_apikey}&url={encoded_url}"
            response = self.session.get(fetch_url, timeout=30)
            # If ZenRows returns 422, retry direct profile URL
            if self.use_zenrows and hasattr(response, 'status_code') and response.status_code == 422:
                self.status_updated.emit("ZenRows returned 422 on profile; retrying direct")
                response = self.session.get(profile_url, timeout=30)
            response.raise_for_status()
            
            soup = BeautifulSoup(response.content, 'html.parser')
            
            # Extract profile information
            profile_data = self.extract_profile_metrics(soup)

            # Emit real-time metrics
            def to_int(text):
                try:
                    return int(re.sub(r'[^0-9]', '', text)) if text is not None else 0
                except Exception:
                    return 0
            metrics = {
                'total_citations': to_int(profile_data.get('total_citations')),
                'h_index': to_int(profile_data.get('h_index')),
                'i10_index': to_int(profile_data.get('i10_index')),
                'co_authors': profile_data.get('co_authors', [])
            }
            self.metrics_updated.emit(metrics)
            
            # Extract publications
            publications = []
            
            # Get publications from the main profile page
            pub_rows = soup.find_all('tr', class_='gsc_a_tr')
            
            for row in pub_rows:
                try:
                    pub_data = self.extract_publication_from_profile_row(row, profile_data)
                    if pub_data:
                        publications.append(pub_data)
                        
                    # Add delay between publications
                    self.random_delay(0.5, 1.5)
                    
                except Exception as e:
                    self.status_updated.emit(f"Error extracting publication: {str(e)}")
                    continue
            
            self.status_updated.emit(f"Extracted {len(publications)} publications from profile")
            return publications
            
        except Exception as e:
            self.status_updated.emit(f"Error scraping Scholar profile: {str(e)}")
            return []

    def extract_profile_metrics(self, soup):
        """Extract profile-level metrics like h-index, total citations, domain"""
        profile_data = {
            'h_index': '',
            'total_citations': '',
            'i10_index': '',
            'domain': '',
            'affiliation': ''
        }
        
        try:
            # Extract citation metrics
            citation_table = soup.find('table', id='gsc_rsb_st')
            if citation_table:
                rows = citation_table.find_all('tr')
                for row in rows:
                    cells = row.find_all('td')
                    if len(cells) >= 2:
                        metric_name = cells[0].get_text(strip=True).lower()
                        metric_value = cells[1].get_text(strip=True)
                        
                        if 'citations' in metric_name and 'all' in metric_name:
                            profile_data['total_citations'] = metric_value
                        elif 'h-index' in metric_name and 'all' in metric_name:
                            profile_data['h_index'] = metric_value
                        elif 'i10-index' in metric_name and 'all' in metric_name:
                            profile_data['i10_index'] = metric_value
            
            # Extract affiliation and domain
            affiliation_elem = soup.find('div', class_='gsc_prf_il')
            if affiliation_elem:
                profile_data['affiliation'] = affiliation_elem.get_text(strip=True)
            
            # Extract research interests (domain)
            interests_elem = soup.find('div', id='gsc_prf_int')
            if interests_elem:
                interests = [a.get_text(strip=True) for a in interests_elem.find_all('a')]
                profile_data['domain'] = ', '.join(interests)

            # Extract co-authors list
            co_authors_section = soup.find('div', id='gsc_rsb_co')
            co_authors = []
            if co_authors_section:
                for a in co_authors_section.find_all('a', class_='gsc_rsb_aa'):
                    name = a.get_text(strip=True)
                    if name:
                        co_authors.append(name)
            profile_data['co_authors'] = co_authors
            
        except Exception as e:
            self.status_updated.emit(f"Error extracting profile metrics: {str(e)}")
        
        return profile_data

    def extract_publication_from_profile_row(self, row, profile_data):
        """Extract detailed publication data from a profile row"""
        try:
            # Get basic publication info
            title_elem = row.find('a', class_='gsc_a_at')
            if not title_elem:
                return None
            
            title = title_elem.get_text(strip=True)
            pub_url = title_elem.get('href', '')
            
            # Get authors and venue
            authors_venue_elem = row.find('div', class_='gs_gray')
            authors_venue = authors_venue_elem.get_text(strip=True) if authors_venue_elem else ''
            
            # Get year
            year_elem = row.find('span', class_='gsc_a_h')
            year_text = year_elem.get_text(strip=True) if year_elem else ''
            year = int(re.sub(r'[^0-9]', '', year_text)) if year_text and re.search(r'\d', year_text) else None
            
            # Get citation count
            citation_elem = row.find('a', class_='gsc_a_ac')
            citation_text = citation_elem.get_text(strip=True) if citation_elem else '0'
            try:
                citations = int(re.sub(r'[^0-9]', '', citation_text)) if citation_text else 0
            except Exception:
                citations = 0
            
            # Parse authors and venue from combined text
            authors, venue = self.parse_authors_venue_from_profile(authors_venue)
            
            # Get detailed info if publication URL is available
            abstract = ''
            if pub_url and pub_url.startswith('/citations?view_op=view_citation'):
                full_url = f"https://scholar.google.com{pub_url}"
                detailed_data = self.get_publication_details(full_url)
                if detailed_data:
                    abstract = detailed_data.get('abstract', '')
                    # Update other fields if they're more complete
                    if detailed_data.get('authors'):
                        authors = detailed_data['authors']
                    if detailed_data.get('venue'):
                        venue = detailed_data['venue']
            
            return {
                'title': title,
                'authors': authors,
                'venue': venue,
                'year': year,
                'citations': citations,
                'abstract': abstract,
                'source': 'Google Scholar Profile',
                'h_index': profile_data.get('h_index', ''),
                'total_citations': profile_data.get('total_citations', ''),
                'domain': profile_data.get('domain', ''),
                'affiliation': profile_data.get('affiliation', '')
            }
            
        except Exception as e:
            self.status_updated.emit(f"Error extracting publication row: {str(e)}")
            return None

    def parse_authors_venue_from_profile(self, authors_venue_text):
        """Parse authors and venue from the combined text in profile view"""
        try:
            # Common patterns for separating authors and venue
            # Usually format is: "Authors - Venue, Year" or "Authors - Venue"
            
            if ' - ' in authors_venue_text:
                parts = authors_venue_text.split(' - ', 1)
                authors = parts[0].strip()
                venue = parts[1].strip()
                
                # Remove year from venue if present
                venue = re.sub(r',\s*\d{4}$', '', venue)
                
                return authors, venue
            else:
                # If no clear separator, try to identify venue patterns
                # Look for common venue indicators
                venue_patterns = [
                    r'(.*?)\s*-\s*(.*(?:conference|journal|proceedings|workshop|symposium|ieee|acm|springer).*)',
                    r'(.*?)\s*,\s*(.*(?:conference|journal|proceedings|workshop|symposium|ieee|acm|springer).*)',
                ]
                
                for pattern in venue_patterns:
                    match = re.search(pattern, authors_venue_text, re.IGNORECASE)
                    if match:
                        return match.group(1).strip(), match.group(2).strip()
                
                # If no pattern matches, assume it's all authors
                return authors_venue_text, ''
                
        except Exception:
            return authors_venue_text, ''

    def get_publication_details(self, pub_url):
        """Get detailed publication information from individual publication page"""
        try:
            self.random_delay(1, 2)
            soup = None
            # Try Oxylabs first when available
            if getattr(self, 'use_oxylabs', False) and self.oxylabs_username and self.oxylabs_password:
                ox_html = self.fetch_html_via_oxylabs(pub_url)
                if ox_html:
                    soup = BeautifulSoup(ox_html, 'html.parser')
            
            if soup is None:
                response = self.session.get(pub_url, timeout=30)
                response.raise_for_status()
                soup = BeautifulSoup(response.content, 'html.parser')
            
            details = {}
            
            # Extract abstract
            abstract_elem = soup.find('div', class_='gsh_small')
            if abstract_elem:
                details['abstract'] = abstract_elem.get_text(strip=True)
            
            # Extract detailed metadata
            metadata_table = soup.find('div', class_='gsc_oci_table')
            if metadata_table:
                rows = metadata_table.find_all('div', class_='gs_scl')
                for row in rows:
                    field_elem = row.find('div', class_='gsc_oci_field')
                    value_elem = row.find('div', class_='gsc_oci_value')
                    
                    if field_elem and value_elem:
                        field = field_elem.get_text(strip=True).lower()
                        value = value_elem.get_text(strip=True)
                        
                        if 'authors' in field:
                            details['authors'] = value
                        elif 'publication' in field or 'journal' in field or 'conference' in field:
                            details['venue'] = value
                        elif 'publication date' in field or 'year' in field:
                            # Extract year from date
                            year_match = re.search(r'\d{4}', value)
                            if year_match:
                                details['year'] = year_match.group()
            
            return details
            
        except Exception as e:
            self.status_updated.emit(f"Error getting publication details: {str(e)}")
            return {}

    def get_google_scholar_browser_scraping(self):
        """
        Use browser-based scraping with anti-detection for Google Scholar
        """
        try:
            self.status_updated.emit("Initializing stealth browser...")
            
            # Initialize browser scraper if not already done
            if not self.browser_scraper:
                self.browser_scraper = GoogleScholarBrowserScraper(headless=True)
            
            self.status_updated.emit(f"Searching for {self.author_name}'s Google Scholar profile...")
            
            # Search for author's profile
            profile_url = self.browser_scraper.search_author_profile(self.author_name)
            
            if not profile_url:
                self.status_updated.emit("No Google Scholar profile found")
                return []
            
            self.status_updated.emit(f"Found profile, scraping data...")
            
            # Scrape profile data
            profile_data = self.browser_scraper.scrape_profile_data(profile_url)

            # Emit metrics from browser profile scrape
            try:
                metrics = {
                    'total_citations': int(profile_data.get('total_citations', 0) or 0),
                    'h_index': int(profile_data.get('h_index', 0) or 0),
                    'i10_index': int(profile_data.get('i10_index', 0) or 0),
                    'co_authors': profile_data.get('co_authors', [])
                }
                self.metrics_updated.emit(metrics)
            except Exception:
                pass
            
            if not profile_data or not profile_data.get('publications'):
                self.status_updated.emit("No publications found in profile")
                return []
            
            publications = profile_data['publications']

            # Ensure source is labeled for browser-scraped publications
            for pub in publications:
                if not pub.get('source'):
                    pub['source'] = 'Google Scholar Profile (Browser)'
            
            # Filter by year range if specified
            if self.start_year and self.end_year:
                filtered_pubs = []
                for pub in publications:
                    pub_year = pub.get('year')
                    if pub_year and isinstance(pub_year, int):
                        if self.start_year <= pub_year <= self.end_year:
                            filtered_pubs.append(pub)
                publications = filtered_pubs
            
            self.status_updated.emit(f"Found {len(publications)} publications using browser scraping")
            return publications
            
        except Exception as e:
            self.status_updated.emit(f"Browser scraping error: {str(e)}")
            return []
        finally:
            # Clean up browser resources
            if self.browser_scraper:
                try:
                    self.browser_scraper.close()
                    self.browser_scraper = None
                except:
                    pass

    def get_google_scholar_scholarly(self):
        """Scrape Google Scholar via the scholarly library as a resilient fallback."""
        try:
            self.status_updated.emit("Starting Google Scholar scrape via Scholarly...")
            # Lazy import scholarly to avoid build-time UserAgent errors
            try:
                from scholarly import scholarly as scholarly_lib
            except Exception as e:
                self.status_updated.emit(f"Scholarly import failed: {e}")
                return []
            # Search for author and choose best match
            search_iter = scholarly_lib.search_author(self.author_name)
            best_author = None
            try:
                for candidate in search_iter:
                    name = candidate.get('name', '') or ''
                    if name.lower() == self.author_name.lower():
                        best_author = candidate
                        break
                    if best_author is None:
                        best_author = candidate
            except Exception:
                pass

            if not best_author:
                self.status_updated.emit("No author found via Scholarly")
                return []

            # Fill author profile to get publications and indices
            try:
                author_full = scholarly_lib.fill(best_author)
            except Exception as e:
                self.status_updated.emit(f"Error filling Scholarly author: {e}")
                return []

            # Emit metrics when available
            try:
                metrics = {
                    'total_citations': int(author_full.get('citedby', 0) or 0),
                    'h_index': int(author_full.get('hindex', 0) or 0),
                    'i10_index': int(author_full.get('i10index', 0) or 0),
                    'co_authors': author_full.get('coauthors', [])
                }
                self.metrics_updated.emit(metrics)
            except Exception:
                pass

            pubs = author_full.get('publications', []) or []
            publications = []

            for idx, p in enumerate(pubs):
                try:
                    # Try to fill publication for richer details; ignore failures
                    try:
                        p = scholarly_lib.fill(p)
                    except Exception:
                        pass

                    bib = p.get('bib', {}) or {}
                    title = bib.get('title') or "Unknown Title"
                    year = bib.get('pub_year')
                    try:
                        year = int(year) if year not in (None, "") else None
                    except Exception:
                        year = None
                    venue = bib.get('journal') or bib.get('conference') or ""
                    authors_txt = bib.get('author') or ""
                    citations = p.get('num_citations', 0) or 0
                    abstract = bib.get('abstract') or ""

                    publications.append({
                        'title': title,
                        'authors': authors_txt,
                        'venue': venue,
                        'year': year,
                        'citations': citations,
                        'abstract': abstract,
                        'source': 'Google Scholar (scholarly)',
                        'affiliation': author_full.get('affiliation', ''),
                        'domain': author_full.get('email_domain', ''),
                        'h_index': author_full.get('hindex', ''),
                        'total_citations': author_full.get('citedby', '')
                    })
                except Exception as e:
                    self.status_updated.emit(f"Error parsing Scholarly pub {idx}: {e}")

            # Filter by year range when provided
            if self.start_year and self.end_year:
                publications = [pub for pub in publications if isinstance(pub.get('year'), int) and self.start_year <= pub['year'] <= self.end_year]

            self.status_updated.emit(f"Found {len(publications)} publications via Scholarly")
            return publications
        except Exception as e:
            self.status_updated.emit(f"Scholarly scraping error: {e}")
            return []

    def run(self):
        """Main execution method"""
        try:
            self.progress_updated.emit(0)
            all_publications = []
            total_sources = 0
            completed_sources = 0
            
            normalized_source = self.source.replace(" (ZenRows)", "").replace(" (Oxylabs)", "")
            # Auto-enable ZenRows/Oxylabs if selected via source
            if self.source.endswith(" (ZenRows)") and not self.use_zenrows:
                self.use_zenrows = True
            if self.source.endswith(" (Oxylabs)") and not self.use_oxylabs:
                self.use_oxylabs = True
            
            # Count total sources to run
            if normalized_source in ['Google Scholar', 'All Sources', 'Scholar + Serper']:
                total_sources += 1
            if normalized_source in ['arXiv', 'All Sources', 'arXiv + Serper']:
                total_sources += 1
            if normalized_source in ['Serper API', 'All Sources', 'Scholar + Serper', 'arXiv + Serper']:
                total_sources += 1
            
            # Google Scholar scraping
            if normalized_source in ['Google Scholar', 'All Sources', 'Scholar + Serper']:
                if self.use_browser_scraping:
                    self.status_updated.emit("Starting Google Scholar browser scraping...")
                    scholar_pubs = self.get_google_scholar_browser_scraping()
                elif self.use_profile_scraping:
                    self.status_updated.emit("Starting Google Scholar profile scraping...")
                    scholar_pubs = self.get_google_scholar_profile_scraping()
                else:
                    self.status_updated.emit("Starting Google Scholar scraping...")
                    scholar_pubs = self.get_google_scholar_publications_profile()

                # Fallback to Scholarly when primary returns empty or zero citations
                try:
                    need_fallback = False
                    if not scholar_pubs:
                        need_fallback = True
                    else:
                        non_zero_citations = any(
                            (isinstance(pub.get('citations'), (int, float)) and (pub.get('citations') or 0) > 0) or
                            (isinstance(pub.get('citations'), str) and pub.get('citations').strip().isdigit() and int(pub.get('citations')) > 0)
                            for pub in scholar_pubs
                        )
                        if not non_zero_citations:
                            need_fallback = True
                    if need_fallback:
                        self.status_updated.emit("Primary Scholar scrape empty/zero; trying Scholarly fallback...")
                        scholar_pubs = self.get_google_scholar_scholarly()
                except Exception as e:
                    self.status_updated.emit(f"Scholar fallback check error: {e}")

                all_publications.extend(scholar_pubs)
                completed_sources += 1
                self.progress_updated.emit(int((completed_sources / total_sources) * 100))
            
            # arXiv scraping
            if normalized_source in ['arXiv', 'All Sources', 'arXiv + Serper']:
                self.status_updated.emit("Starting arXiv scraping...")
                arxiv_pubs = self.get_arxiv_publications()
                all_publications.extend(arxiv_pubs)
                completed_sources += 1
                self.progress_updated.emit(int((completed_sources / total_sources) * 100))
            
            # Serper API scraping
            if normalized_source in ['Serper API', 'All Sources', 'Scholar + Serper', 'arXiv + Serper']:
                self.status_updated.emit("Starting Serper API search...")
                serper_pubs = self.get_serpapi_publications()
                all_publications.extend(serper_pubs)
                completed_sources += 1
                self.progress_updated.emit(int((completed_sources / total_sources) * 100))
            
            if all_publications:
                # Remove duplicates across all sources
                self.status_updated.emit(f"Found {len(all_publications)} total publications from all sources")
                unique_publications = self.remove_duplicate_publications(all_publications)
                self.status_updated.emit(f"After global deduplication: {len(unique_publications)} unique publications")
                
                # Convert to DataFrame
                df = pd.DataFrame(unique_publications)
                
                # Ensure consistent columns
                expected_columns = ['title', 'authors', 'venue', 'year', 'citations', 'abstract', 'source']
                profile_columns = ['h_index', 'total_citations', 'domain', 'affiliation']
                
                # Add profile columns if they exist in the data
                for col in profile_columns:
                    if col in df.columns and not df[col].isna().all():
                        expected_columns.append(col)
                
                for col in expected_columns:
                    if col not in df.columns:
                        df[col] = ''
                
                # Reorder columns
                df = df[expected_columns]
                
                # Post-fetch year filtering to ensure UI control is respected
                if self.start_year is not None and self.end_year is not None:
                    try:
                        df['year'] = pd.to_numeric(df['year'], errors='coerce')
                        df = df[(df['year'] >= self.start_year) & (df['year'] <= self.end_year)]
                    except Exception as e:
                        self.status_updated.emit(f"Warning: year filtering failed: {e}")
                
                # Sort by year (descending) and citations (descending)
                df = df.sort_values(['year', 'citations'], ascending=[False, False], na_position='last')
                
                # Compute metrics from filtered results
                total_citations = int(pd.to_numeric(df['citations'], errors='coerce').fillna(0).sum()) if not df.empty else 0
                # h-index: count of publications with citations >= rank
                citations_sorted = sorted(pd.to_numeric(df['citations'], errors='coerce').fillna(0).astype(int).tolist(), reverse=True)
                h_idx = 0
                for i, c in enumerate(citations_sorted, start=1):
                    if c >= i:
                        h_idx = i
                    else:
                        break
                i10_idx = sum(1 for c in citations_sorted if c >= 10)
                
                # Co-authors extraction (simple unique list across filtered df)
                co_authors = []
                if 'authors' in df.columns and not df.empty:
                    try:
                        all_authors = df['authors'].dropna().astype(str).tolist()
                        tokens = []
                        for s in all_authors:
                            tokens.extend([a.strip() for a in re.split(r'[;,]', s) if a.strip()])
                        # Exclude the searched author name if provided
                        if self.author_name:
                            searched = self.author_name.strip().lower()
                            tokens = [t for t in tokens if t.strip().lower() != searched]
                        # Deduplicate preserving order
                        seen = set()
                        co_authors = [t for t in tokens if not (t in seen or seen.add(t))]
                    except Exception:
                        co_authors = []
                
                # Emit metrics based on filtered publications
                self.metrics_updated.emit({
                    'total_citations': total_citations,
                    'h_index': h_idx,
                    'i10_index': i10_idx,
                    'co_authors': co_authors
                })
                
                self.status_updated.emit(f"Successfully scraped {len(df)} publications!")
                self.data_ready.emit(df)
            else:
                self.status_updated.emit("No publications found matching the criteria.")
                self.data_ready.emit(pd.DataFrame())
                
        except Exception as e:
            self.error_occurred.emit(f"Scraping failed: {str(e)}")

class CSVBulkWorker(QThread):
    progress_updated = pyqtSignal(int)
    status_updated = pyqtSignal(str)
    data_ready = pyqtSignal(pd.DataFrame)
    error_occurred = pyqtSignal(str)
    author_completed = pyqtSignal(str, int)  # author_name, publications_count

    def __init__(self, csv_file_path, year_range, source, use_profile_scraping=False, use_browser_scraping=False, use_zenrows=False, zenrows_apikey=None, use_oxylabs=False, oxylabs_username=None, oxylabs_password=None):
        super().__init__()
        self.csv_file_path = csv_file_path
        self.year_range = year_range
        self.source = source
        self.use_profile_scraping = use_profile_scraping
        self.use_browser_scraping = use_browser_scraping
        self.use_zenrows = use_zenrows
        self.zenrows_apikey = zenrows_apikey
        self.use_oxylabs = use_oxylabs
        self.oxylabs_username = oxylabs_username
        self.oxylabs_password = oxylabs_password
        self.authors_list = []
        self.all_publications = []

    def load_authors_from_csv(self, file_path):
        """Load authors from CSV file with flexible column detection"""
        import csv
        authors = []
        encodings = ['utf-8', 'utf-8-sig', 'latin1', 'cp1252']
        
        for encoding in encodings:
            try:
                with open(file_path, 'r', encoding=encoding, newline='') as file:
                    # Try to detect delimiter
                    sample = file.read(1024)
                    file.seek(0)
                    
                    sniffer = csv.Sniffer()
                    delimiter = sniffer.sniff(sample).delimiter
                    
                    reader = csv.DictReader(file, delimiter=delimiter)
                    headers = [h.lower().strip() for h in reader.fieldnames]
                    
                    # Find author name column
                    author_col = None
                    for col in ['author', 'name', 'author_name', 'full_name', 'researcher', 'scientist']:
                        if col in headers:
                            author_col = col
                            break
                    
                    # If no standard column found, use first column
                    if not author_col and headers:
                        author_col = reader.fieldnames[0]
                    
                    # Find email column
                    email_col = None
                    for col in ['email', 'email_address', 'mail']:
                        if col in headers:
                            email_col = col
                            break
                    
                    # Read authors
                    for row in reader:
                        if author_col and row.get(author_col, '').strip():
                            author_name = row[author_col].strip()
                            email = row.get(email_col, '').strip() if email_col else ''
                            authors.append({
                                'name': author_name,
                                'email': email
                            })
                    
                    break  # Successfully read with this encoding
                    
            except (UnicodeDecodeError, UnicodeError):
                continue  # Try next encoding
            except Exception as e:
                continue
        
        return authors

    def run(self):
        """Process all authors from CSV"""
        try:
            # Load authors from CSV file
            self.authors_list = self.load_authors_from_csv(self.csv_file_path)
            
            total_authors = len(self.authors_list)
            if total_authors == 0:
                self.error_occurred.emit("No valid authors found in CSV file")
                return
            
            self.status_updated.emit(f"Starting bulk processing of {total_authors} authors...")
            
            for i, author_info in enumerate(self.authors_list):
                author_name = author_info['name']
                email = author_info['email']
                
                self.status_updated.emit(f"Processing author {i+1}/{total_authors}: {author_name}")
                
                # Create worker for this author
                worker = AdvancedScrapingWorker(author_name, email, self.year_range, self.source, self.use_profile_scraping, self.use_browser_scraping, self.use_zenrows, self.zenrows_apikey, self.use_oxylabs, self.oxylabs_username, self.oxylabs_password)
                
                # Run the worker synchronously
                normalized_source = self.source.replace(" (ZenRows)", "").replace(" (Oxylabs)", "")
                if normalized_source in ["All Sources", "Google Scholar", "Scholar + Serper"]:
                    if self.use_browser_scraping:
                        publications = worker.get_google_scholar_browser_scraping()
                    elif self.use_profile_scraping:
                        publications = worker.get_google_scholar_profile_scraping()
                    else:
                        publications = worker.get_google_scholar_publications_profile()

                    # Fallback to Scholarly when primary returns empty or zero citations
                    try:
                        need_fallback = False
                        if not publications:
                            need_fallback = True
                        else:
                            non_zero_citations = any(
                                (isinstance(pub.get('citations'), (int, float)) and (pub.get('citations') or 0) > 0) or
                                (isinstance(pub.get('citations'), str) and pub.get('citations').strip().isdigit() and int(pub.get('citations')) > 0)
                                for pub in publications
                            )
                            if not non_zero_citations:
                                need_fallback = True
                        if need_fallback:
                            self.status_updated.emit(f"{author_name}: primary Scholar scrape empty/zero; trying Scholarly fallback...")
                            publications = worker.get_google_scholar_scholarly()
                    except Exception as e:
                        self.status_updated.emit(f"{author_name}: Scholar fallback check error: {e}")

                    for pub in publications:
                        if not pub.get('source'):
                            pub['source'] = 'Google Scholar'
                        pub['author_searched'] = author_name
                        self.all_publications.append(pub)
                
                if self.source in ["All Sources", "arXiv", "arXiv + Serper"]:
                    publications = worker.get_arxiv_publications()
                    for pub in publications:
                        pub['source'] = 'arXiv'
                        pub['author_searched'] = author_name
                        self.all_publications.append(pub)
                
                if self.source in ["All Sources", "Serper API", "Scholar + Serper", "arXiv + Serper"]:
                    publications = worker.get_serpapi_publications()
                    for pub in publications:
                        pub['source'] = 'Serper API'
                        pub['author_searched'] = author_name
                        self.all_publications.append(pub)
                
                # Count publications for this author
                author_pubs = [p for p in self.all_publications if p.get('author_searched') == author_name]
                self.author_completed.emit(author_name, len(author_pubs))
                
                # Update progress
                progress = int((i + 1) / total_authors * 100)
                self.progress_updated.emit(progress)
                
                # Add delay between authors to be respectful
                time.sleep(random.uniform(2, 4))
            
            # Convert to DataFrame
            if self.all_publications:
                df = pd.DataFrame(self.all_publications)
                # Reorder columns to put author_searched first
                cols = ['author_searched'] + [col for col in df.columns if col != 'author_searched']
                df = df[cols]
                
                # Apply post-fetch year filtering for bulk mode if a range is set
                if self.year_range is not None:
                    start_year, end_year = self.year_range
                    try:
                        df['year'] = pd.to_numeric(df['year'], errors='coerce')
                        df = df[(df['year'] >= start_year) & (df['year'] <= end_year)]
                    except Exception as e:
                        self.status_updated.emit(f"Warning: bulk year filtering failed: {e}")
                
                # Sort by year and citations for consistency
                if 'citations' in df.columns:
                    df = df.sort_values(['year', 'citations'], ascending=[False, False], na_position='last')
                else:
                    df = df.sort_values(['year'], ascending=[False], na_position='last')
                
                self.data_ready.emit(df)
                self.status_updated.emit(f"Bulk processing completed! Found {len(df)} publications after filtering")
            else:
                self.status_updated.emit("No publications found for any authors")
                self.data_ready.emit(pd.DataFrame())
                
        except Exception as e:
            self.error_occurred.emit(f"Bulk processing error: {str(e)}")

class PublicationScraperGUI(QMainWindow):
    def __init__(self):
        super().__init__()
        self.worker = None
        self.csv_worker = None
        self.init_ui()

    def init_ui(self):
        self.setWindowTitle("Advanced Publication Scraper with CSV Bulk Upload")
        self.setGeometry(100, 100, 1400, 900)

        # Central widget
        central_widget = QWidget()
        self.setCentralWidget(central_widget)

        # Main layout
        main_layout = QVBoxLayout(central_widget)

        # Create tab widget for single vs bulk processing
        self.tab_widget = QTabWidget()
        main_layout.addWidget(self.tab_widget)

        # Single Author Tab
        single_tab = QWidget()
        self.tab_widget.addTab(single_tab, "Single Author")
        self.setup_single_author_tab(single_tab)

        # Bulk CSV Tab
        bulk_tab = QWidget()
        self.tab_widget.addTab(bulk_tab, "Bulk CSV Upload")
        self.setup_bulk_csv_tab(bulk_tab)

        # Progress bar (shared)
        self.progress_bar = QProgressBar()
        self.progress_bar.setVisible(False)
        main_layout.addWidget(self.progress_bar)

        # Status label (shared)
        self.status_label = QLabel("Ready to search")
        main_layout.addWidget(self.status_label)

        # Splitter for results and logs (shared)
        splitter = QSplitter(Qt.Horizontal)

        # Results table
        self.table_view = QTableView()
        self.table_view.setSortingEnabled(True)
        splitter.addWidget(self.table_view)

        # Log area
        self.log_area = QTextEdit()
        self.log_area.setMaximumWidth(400)
        self.log_area.setFont(QFont("Consolas", 9))
        splitter.addWidget(self.log_area)

        splitter.setSizes([1000, 400])
        main_layout.addWidget(splitter)

    def setup_single_author_tab(self, tab_widget):
        """Setup the single author search tab"""
        layout = QVBoxLayout(tab_widget)
        
        # Input section
        input_group = QGroupBox("Author Information")
        input_layout = QVBoxLayout(input_group)
        
        # Author name
        author_layout = QHBoxLayout()
        author_layout.addWidget(QLabel("Author Name:"))
        self.author_input = QLineEdit()
        self.author_input.setPlaceholderText("Enter author's full name")
        author_layout.addWidget(self.author_input)
        input_layout.addLayout(author_layout)

        # Email
        email_layout = QHBoxLayout()
        email_layout.addWidget(QLabel("Email (optional):"))
        self.email_input = QLineEdit()
        self.email_input.setPlaceholderText("Enter author's email for better matching")
        email_layout.addWidget(self.email_input)
        input_layout.addLayout(email_layout)

        layout.addWidget(input_group)

        # Controls section
        controls_group = QGroupBox("Search Options")
        controls_layout = QVBoxLayout(controls_group)
        
        # Search method selection
        method_layout = QHBoxLayout()
        method_layout.addWidget(QLabel("Search Method:"))
        self.use_profile_scraping = QCheckBox("Use Google Scholar Profile Scraping")
        self.use_profile_scraping.setToolTip("When checked, searches for 'author name + google scholar' in Google and scrapes their complete profile")
        method_layout.addWidget(self.use_profile_scraping)
        
        self.use_browser_scraping = QCheckBox("Use Browser-Based Scraping")
        self.use_browser_scraping.setToolTip("Use stealth browser with anti-detection to combat rate limits (slower but more reliable)")
        method_layout.addWidget(self.use_browser_scraping)
        
        method_layout.addStretch()
        controls_layout.addLayout(method_layout)
        
        # ZenRows handled via Source selection; keep hidden controls for compatibility
        zen_layout = QHBoxLayout()
        zen_label = QLabel("ZenRows:")
        zen_label.setVisible(False)
        zen_layout.addWidget(zen_label)
        self.use_zenrows_checkbox = QCheckBox("Use ZenRows")
        self.use_zenrows_checkbox.setToolTip("Fetch Scholar pages via ZenRows API to reduce CAPTCHAs")
        self.use_zenrows_checkbox.setVisible(False)
        zen_layout.addWidget(self.use_zenrows_checkbox)
        self.zenrows_key_input = QLineEdit()
        self.zenrows_key_input.setPlaceholderText("ZenRows API Key")
        self.zenrows_key_input.setEchoMode(QLineEdit.Normal)
        self.zenrows_key_input.setMinimumWidth(260)
        self.zenrows_key_input.setVisible(False)
        zen_layout.addWidget(self.zenrows_key_input)
        zen_layout.addStretch()
        controls_layout.addLayout(zen_layout)

        # Oxylabs handled via Source selection; keep hidden controls for compatibility
        ox_layout = QHBoxLayout()
        ox_label = QLabel("Oxylabs:")
        ox_label.setVisible(False)
        ox_layout.addWidget(ox_label)
        self.use_oxylabs_checkbox = QCheckBox("Use Oxylabs")
        self.use_oxylabs_checkbox.setToolTip("Fetch Scholar pages via Oxylabs to reduce CAPTCHAs")
        self.use_oxylabs_checkbox.setVisible(False)
        ox_layout.addWidget(self.use_oxylabs_checkbox)
        self.oxylabs_username_input = QLineEdit()
        self.oxylabs_username_input.setPlaceholderText("Oxylabs Username")
        self.oxylabs_username_input.setEchoMode(QLineEdit.Normal)
        self.oxylabs_username_input.setMinimumWidth(160)
        self.oxylabs_username_input.setVisible(False)
        ox_layout.addWidget(self.oxylabs_username_input)
        self.oxylabs_password_input = QLineEdit()
        self.oxylabs_password_input.setPlaceholderText("Oxylabs Password")
        self.oxylabs_password_input.setEchoMode(QLineEdit.Password)
        self.oxylabs_password_input.setMinimumWidth(160)
        self.oxylabs_password_input.setVisible(False)
        ox_layout.addWidget(self.oxylabs_password_input)
        ox_layout.addStretch()
        controls_layout.addLayout(ox_layout)
        
        # Year range and source
        options_layout = QHBoxLayout()
        
        options_layout.addWidget(QLabel("Year Range:"))
        self.year_combo = QComboBox()
        self.year_combo.addItems(["All years", "Last year", "Last 2 years", "Last 5 years", "Last 10 years"])
        options_layout.addWidget(self.year_combo)

        options_layout.addWidget(QLabel("Source:"))
        self.source_combo = QComboBox()
        self.source_combo.addItems([
            "All Sources",
            "All Sources (ZenRows)",
            "All Sources (Oxylabs)",
            "Google Scholar",
            "Google Scholar (ZenRows)",
            "Google Scholar (Oxylabs)",
            "arXiv",
            "Serper API",
            "Scholar + Serper",
            "Scholar + Serper (ZenRows)",
            "Scholar + Serper (Oxylabs)",
            "arXiv + Serper"
        ])
        options_layout.addWidget(self.source_combo)

        # Make source selection control ZenRows/Oxylabs availability
        self.source_combo.currentTextChanged.connect(self.update_zenrows_availability)
        self.source_combo.currentTextChanged.connect(self.update_oxylabs_availability)

        controls_layout.addLayout(options_layout)

        # Initialize ZenRows/Oxylabs availability based on default source
        self.update_zenrows_availability(self.source_combo.currentText())
        self.update_oxylabs_availability(self.source_combo.currentText())

        # Search button
        button_layout = QHBoxLayout()
        self.search_button = QPushButton("Search Publications")
        self.search_button.clicked.connect(self.start_search)
        self.search_button.setStyleSheet("QPushButton { background-color: #4CAF50; color: white; font-weight: bold; padding: 8px; }")
        button_layout.addWidget(self.search_button)
        controls_layout.addLayout(button_layout)

        layout.addWidget(controls_group)

        # Author Metrics
        metrics_group = QGroupBox("Author Metrics")
        metrics_layout = QVBoxLayout(metrics_group)

        metrics_row = QHBoxLayout()
        metrics_row.addWidget(QLabel("Citations:"))
        self.metrics_citations_value = QLabel("-")
        metrics_row.addWidget(self.metrics_citations_value)
        metrics_row.addSpacing(20)
        metrics_row.addWidget(QLabel("h-index:"))
        self.metrics_hindex_value = QLabel("-")
        metrics_row.addWidget(self.metrics_hindex_value)
        metrics_row.addSpacing(20)
        metrics_row.addWidget(QLabel("i10-index:"))
        self.metrics_i10index_value = QLabel("-")
        metrics_row.addWidget(self.metrics_i10index_value)
        metrics_row.addStretch()
        metrics_layout.addLayout(metrics_row)

        metrics_layout.addWidget(QLabel("Co-authors:"))
        self.coauthors_list = QTextEdit()
        self.coauthors_list.setReadOnly(True)
        self.coauthors_list.setMaximumHeight(100)
        metrics_layout.addWidget(self.coauthors_list)

        layout.addWidget(metrics_group)
        layout.addStretch()

    def setup_bulk_csv_tab(self, tab_widget):
        """Setup the bulk CSV upload tab"""
        layout = QVBoxLayout(tab_widget)
        
        # CSV Upload section
        csv_group = QGroupBox("CSV File Upload")
        csv_layout = QVBoxLayout(csv_group)
        
        # Instructions
        instructions = QLabel("""
        <b>CSV File Format Instructions:</b><br>
        • The CSV file should contain author names in a column named: 'author', 'name', 'author_name', 'full_name', 'researcher', or 'scientist'<br>
        • Optionally include an 'email' column for better matching<br>
        • If no standard column names are found, the first column will be used as author names<br>
        • Example CSV format:<br>
        &nbsp;&nbsp;author,email<br>
        &nbsp;&nbsp;John Smith,john.smith@university.edu<br>
        &nbsp;&nbsp;Jane Doe,jane.doe@research.org
        """)
        instructions.setWordWrap(True)
        instructions.setStyleSheet("QLabel { background-color: #f0f0f0; padding: 10px; border: 1px solid #ccc; }")
        csv_layout.addWidget(instructions)
        
        # File selection
        file_layout = QHBoxLayout()
        file_layout.addWidget(QLabel("CSV File:"))
        self.csv_file_input = QLineEdit()
        self.csv_file_input.setPlaceholderText("Select a CSV file containing author names")
        self.csv_file_input.setReadOnly(True)
        file_layout.addWidget(self.csv_file_input)
        
        self.browse_button = QPushButton("Browse...")
        self.browse_button.clicked.connect(self.browse_csv_file)
        file_layout.addWidget(self.browse_button)
        
        csv_layout.addLayout(file_layout)
        layout.addWidget(csv_group)

        # Bulk Controls section
        bulk_controls_group = QGroupBox("Bulk Search Options")
        bulk_controls_layout = QVBoxLayout(bulk_controls_group)
        
        # Year range and source for bulk
        bulk_options_layout = QHBoxLayout()
        
        bulk_options_layout.addWidget(QLabel("Year Range:"))
        self.bulk_year_combo = QComboBox()
        self.bulk_year_combo.addItems(["All years", "Last year", "Last 2 years", "Last 5 years", "Last 10 years"])
        bulk_options_layout.addWidget(self.bulk_year_combo)

        bulk_options_layout.addWidget(QLabel("Source:"))
        self.bulk_source_combo = QComboBox()
        self.bulk_source_combo.addItems([
            "All Sources",
            "All Sources (ZenRows)",
            "All Sources (Oxylabs)",
            "Google Scholar",
            "Google Scholar (ZenRows)",
            "Google Scholar (Oxylabs)",
            "arXiv",
            "Serper API",
            "Scholar + Serper",
            "Scholar + Serper (ZenRows)",
            "Scholar + Serper (Oxylabs)",
            "arXiv + Serper"
        ])
        bulk_options_layout.addWidget(self.bulk_source_combo)

        # Make bulk source selection control ZenRows/Oxylabs availability
        self.bulk_source_combo.currentTextChanged.connect(self.update_bulk_zenrows_availability)
        self.bulk_source_combo.currentTextChanged.connect(self.update_bulk_oxylabs_availability)

        bulk_controls_layout.addLayout(bulk_options_layout)

        # ZenRows toggle and API key (bulk)
        bulk_zen_layout = QHBoxLayout()
        zen_label = QLabel("ZenRows:")
        zen_label.setVisible(False)
        bulk_zen_layout.addWidget(zen_label)
        self.bulk_use_zenrows_checkbox = QCheckBox("Use ZenRows")
        self.bulk_use_zenrows_checkbox.setToolTip("Fetch Scholar pages via ZenRows API to reduce CAPTCHAs during bulk runs")
        self.bulk_use_zenrows_checkbox.setVisible(False)
        bulk_zen_layout.addWidget(self.bulk_use_zenrows_checkbox)
        self.bulk_zenrows_key_input = QLineEdit()
        self.bulk_zenrows_key_input.setPlaceholderText("ZenRows API Key")
        self.bulk_zenrows_key_input.setEchoMode(QLineEdit.Normal)
        self.bulk_zenrows_key_input.setMinimumWidth(260)
        self.bulk_zenrows_key_input.setVisible(False)
        bulk_zen_layout.addWidget(self.bulk_zenrows_key_input)
        bulk_zen_layout.addStretch()
        bulk_controls_layout.addLayout(bulk_zen_layout)

        # Oxylabs toggle and credentials (bulk)
        bulk_ox_layout = QHBoxLayout()
        ox_label = QLabel("Oxylabs:")
        ox_label.setVisible(False)
        bulk_ox_layout.addWidget(ox_label)
        self.bulk_use_oxylabs_checkbox = QCheckBox("Use Oxylabs")
        self.bulk_use_oxylabs_checkbox.setToolTip("Fetch Scholar pages via Oxylabs to reduce CAPTCHAs during bulk runs")
        self.bulk_use_oxylabs_checkbox.setVisible(False)
        bulk_ox_layout.addWidget(self.bulk_use_oxylabs_checkbox)
        self.bulk_oxylabs_username_input = QLineEdit()
        self.bulk_oxylabs_username_input.setPlaceholderText("Oxylabs Username")
        self.bulk_oxylabs_username_input.setEchoMode(QLineEdit.Normal)
        self.bulk_oxylabs_username_input.setMinimumWidth(160)
        self.bulk_oxylabs_username_input.setVisible(False)
        bulk_ox_layout.addWidget(self.bulk_oxylabs_username_input)
        self.bulk_oxylabs_password_input = QLineEdit()
        self.bulk_oxylabs_password_input.setPlaceholderText("Oxylabs Password")
        self.bulk_oxylabs_password_input.setEchoMode(QLineEdit.Password)
        self.bulk_oxylabs_password_input.setMinimumWidth(160)
        self.bulk_oxylabs_password_input.setVisible(False)
        bulk_ox_layout.addWidget(self.bulk_oxylabs_password_input)
        bulk_ox_layout.addStretch()
        bulk_controls_layout.addLayout(bulk_ox_layout)

        # Initialize bulk ZenRows/Oxylabs availability now that controls exist
        self.update_bulk_zenrows_availability(self.bulk_source_combo.currentText())
        self.update_bulk_oxylabs_availability(self.bulk_source_combo.currentText())

        # Bulk search button
        bulk_button_layout = QHBoxLayout()
        self.bulk_search_button = QPushButton("Start Bulk Processing")
        self.bulk_search_button.clicked.connect(self.start_bulk_search)
        self.bulk_search_button.setStyleSheet("QPushButton { background-color: #2196F3; color: white; font-weight: bold; padding: 8px; }")
        self.bulk_search_button.setEnabled(False)
        bulk_button_layout.addWidget(self.bulk_search_button)
        
        self.stop_bulk_button = QPushButton("Stop Processing")
        self.stop_bulk_button.clicked.connect(self.stop_bulk_search)
        self.stop_bulk_button.setStyleSheet("QPushButton { background-color: #f44336; color: white; font-weight: bold; padding: 8px; }")
        self.stop_bulk_button.setEnabled(False)
        bulk_button_layout.addWidget(self.stop_bulk_button)
        
        bulk_controls_layout.addLayout(bulk_button_layout)

        layout.addWidget(bulk_controls_group)
        
        # Progress info for bulk processing
        self.bulk_progress_label = QLabel("No bulk processing in progress")
        self.bulk_progress_label.setStyleSheet("QLabel { font-weight: bold; color: #666; }")
        layout.addWidget(self.bulk_progress_label)
        
        layout.addStretch()

    def get_year_range(self):
        """Convert year selection to actual years"""
        selection = self.year_combo.currentText()
        from datetime import datetime
        current_year = datetime.now().year
        
        if selection == "All years":
            return None
        elif selection == "Last year":
            return (current_year - 1, current_year)
        elif selection == "Last 2 years":
            return (current_year - 2, current_year)
        elif selection == "Last 5 years":
            return (current_year - 5, current_year)
        elif selection == "Last 10 years":
            return (current_year - 10, current_year)
        return None

    def source_includes_scholar(self, source_text: str) -> bool:
        try:
            s = (source_text or "").strip()
        except Exception:
            s = ""
        # Normalize ZenRows/Oxylabs variants to base source
        normalized = s.replace(" (ZenRows)", "").replace(" (Oxylabs)", "")
        return normalized in ["All Sources", "Google Scholar", "Scholar + Serper"]

    def source_implies_zenrows(self, source_text: str) -> bool:
        """Return True when the selected source explicitly routes via ZenRows."""
        try:
            s = (source_text or "").strip()
        except Exception:
            s = ""
        return s.endswith(" (ZenRows)")

    def get_embedded_zenrows_key(self):
        """Return embedded ZenRows API key; UI does not request it."""
        # Embedded ZenRows API key provided by user
        return "a5b2a41af19a991f10c210958c067f75b51a25b8"

    def update_zenrows_availability(self, source_text: str):
        # Enable ZenRows only when a Scholar-inclusive source is selected
        scholar_ok = self.source_includes_scholar(source_text)
        self.use_zenrows_checkbox.setEnabled(scholar_ok)
        self.zenrows_key_input.setEnabled(scholar_ok)
        if not scholar_ok:
            # Ensure checkbox is off to avoid confusion
            self.use_zenrows_checkbox.setChecked(False)
            self.use_zenrows_checkbox.setToolTip("ZenRows applies only to Google Scholar sources.")
        else:
            self.use_zenrows_checkbox.setToolTip("Fetch Scholar pages via ZenRows API to reduce CAPTCHAs")

    def update_bulk_zenrows_availability(self, source_text: str):
        scholar_ok = self.source_includes_scholar(source_text)
        self.bulk_use_zenrows_checkbox.setEnabled(scholar_ok)
        self.bulk_zenrows_key_input.setEnabled(scholar_ok)
        if not scholar_ok:
            self.bulk_use_zenrows_checkbox.setChecked(False)
            self.bulk_use_zenrows_checkbox.setToolTip("ZenRows applies only to Google Scholar sources in bulk.")
        else:
            self.bulk_use_zenrows_checkbox.setToolTip("Fetch Scholar pages via ZenRows API to reduce CAPTCHAs during bulk runs")

    def source_implies_oxylabs(self, source_text: str) -> bool:
        """Return True when the selected source explicitly routes via Oxylabs."""
        try:
            s = (source_text or "").strip()
        except Exception:
            s = ""
        return s.endswith(" (Oxylabs)")

    def get_embedded_oxylabs_creds(self):
        """Return embedded Oxylabs credentials; UI does not require them.
        Reads environment variables `OXYLABS_USERNAME` and `OXYLABS_PASSWORD` if present.
        """
        try:
            username = os.environ.get("OXYLABS_USERNAME") or ""
            password = os.environ.get("OXYLABS_PASSWORD") or ""
            if username and password:
                return {"username": username, "password": password}
            return None
        except Exception:
            return None

    def update_oxylabs_availability(self, source_text: str):
        # Enable Oxylabs only when a Scholar-inclusive source is selected
        scholar_ok = self.source_includes_scholar(source_text)
        # Single author controls may exist depending on tab context
        if hasattr(self, "use_oxylabs_checkbox"):
            self.use_oxylabs_checkbox.setEnabled(scholar_ok)
        if hasattr(self, "oxylabs_username_input"):
            self.oxylabs_username_input.setEnabled(scholar_ok)
        if hasattr(self, "oxylabs_password_input"):
            self.oxylabs_password_input.setEnabled(scholar_ok)
        if hasattr(self, "use_oxylabs_checkbox"):
            if not scholar_ok:
                self.use_oxylabs_checkbox.setChecked(False)
                self.use_oxylabs_checkbox.setToolTip("Oxylabs applies only to Google Scholar sources.")
            else:
                self.use_oxylabs_checkbox.setToolTip("Fetch Scholar pages via Oxylabs to reduce CAPTCHAs")

    def update_bulk_oxylabs_availability(self, source_text: str):
        scholar_ok = self.source_includes_scholar(source_text)
        if hasattr(self, "bulk_use_oxylabs_checkbox"):
            self.bulk_use_oxylabs_checkbox.setEnabled(scholar_ok)
        if hasattr(self, "bulk_oxylabs_username_input"):
            self.bulk_oxylabs_username_input.setEnabled(scholar_ok)
        if hasattr(self, "bulk_oxylabs_password_input"):
            self.bulk_oxylabs_password_input.setEnabled(scholar_ok)
        if hasattr(self, "bulk_use_oxylabs_checkbox"):
            if not scholar_ok:
                self.bulk_use_oxylabs_checkbox.setChecked(False)
                self.bulk_use_oxylabs_checkbox.setToolTip("Oxylabs applies only to Google Scholar sources in bulk.")
            else:
                self.bulk_use_oxylabs_checkbox.setToolTip("Fetch Scholar pages via Oxylabs to reduce CAPTCHAs during bulk runs")

    def start_search(self):
        """Start the scraping process"""
        author_name = self.author_input.text().strip()
        if not author_name:
            QMessageBox.warning(self, "Warning", "Please enter an author name.")
            return

        email = self.email_input.text().strip()
        year_range = self.get_year_range()
        source = self.source_combo.currentText()

        # Disable search button and show progress
        self.search_button.setEnabled(False)
        self.progress_bar.setVisible(True)
        self.progress_bar.setValue(0)
        self.log_area.clear()
        self.reset_metrics_display()
        self.log_area.append(f"Starting search for: {author_name}")
        if year_range:
            self.log_area.append(f"Year range: {year_range[0]} - {year_range[1]}")
        self.log_area.append(f"Source: {source}")
        self.log_area.append("-" * 50)

        # Get checkbox values for scraping options
        use_profile_scraping = self.use_profile_scraping.isChecked()
        use_browser_scraping = self.use_browser_scraping.isChecked()

        # Auto-enable ZenRows based on source selection; UI does not ask for key
        use_zenrows = self.source_implies_zenrows(source) and self.source_includes_scholar(source)
        zenrows_key = self.get_embedded_zenrows_key() if use_zenrows else None
        if use_zenrows and not zenrows_key:
            self.log_area.append("ZenRows selected but no embedded API key is set.")

        # Auto-enable Oxylabs based on source selection; UI does not ask for creds
        use_oxylabs = self.source_implies_oxylabs(source) and self.source_includes_scholar(source)
        ox_creds = self.get_embedded_oxylabs_creds() if use_oxylabs else None
        ox_user = ox_creds.get("username") if isinstance(ox_creds, dict) else None
        ox_pass = ox_creds.get("password") if isinstance(ox_creds, dict) else None
        if use_oxylabs and (not ox_user or not ox_pass):
            self.log_area.append("Oxylabs selected but no embedded credentials are set.")

        # Create and start worker thread
        self.worker = AdvancedScrapingWorker(author_name, email, year_range, source, use_profile_scraping, use_browser_scraping, use_zenrows, zenrows_key, use_oxylabs, ox_user, ox_pass)
        self.worker.progress_updated.connect(self.update_progress)
        self.worker.status_updated.connect(self.update_status)
        self.worker.data_ready.connect(self.display_results)
        self.worker.error_occurred.connect(self.handle_error)
        self.worker.metrics_updated.connect(self.update_metrics)
        self.worker.finished.connect(self.search_finished)
        self.worker.start()

    def update_progress(self, value):
        """Update progress bar"""
        self.progress_bar.setValue(value)

    def update_status(self, message):
        """Update status label and log"""
        self.status_label.setText(message)
        self.log_area.append(message)
    
    def log(self, message):
        """Log a message to the log area"""
        self.log_area.append(message)
        self.log_area.verticalScrollBar().setValue(self.log_area.verticalScrollBar().maximum())

    def update_metrics(self, metrics: dict):
        """Update Author Metrics section from worker signal"""
        try:
            citations = metrics.get('total_citations')
            h_index = metrics.get('h_index')
            i10_index = metrics.get('i10_index')
            co_authors = metrics.get('co_authors', [])

            if hasattr(self, 'metrics_citations_value'):
                self.metrics_citations_value.setText(str(citations) if citations is not None else '-')
            if hasattr(self, 'metrics_hindex_value'):
                self.metrics_hindex_value.setText(str(h_index) if h_index is not None else '-')
            if hasattr(self, 'metrics_i10index_value'):
                self.metrics_i10index_value.setText(str(i10_index) if i10_index is not None else '-')
            if hasattr(self, 'coauthors_list'):
                if isinstance(co_authors, list):
                    self.coauthors_list.setPlainText("\n".join(co_authors))
                else:
                    self.coauthors_list.setPlainText(str(co_authors))
        except Exception as e:
            self.log(f"Error updating metrics: {e}")

    def reset_metrics_display(self):
        """Reset metrics UI to placeholders before each search"""
        try:
            if hasattr(self, 'metrics_citations_value'):
                self.metrics_citations_value.setText('-')
            if hasattr(self, 'metrics_hindex_value'):
                self.metrics_hindex_value.setText('-')
            if hasattr(self, 'metrics_i10index_value'):
                self.metrics_i10index_value.setText('-')
            if hasattr(self, 'coauthors_list'):
                self.coauthors_list.clear()
        except Exception:
            pass

    def update_metrics_from_df_fallback(self, df):
        """Compute metrics and co-authors from the displayed DataFrame when signals are missing."""
        try:
            if df is None or df.empty:
                return

            # Skip in bulk mode if multiple authors processed are indicated
            if isinstance(df, pd.DataFrame) and 'author_searched' in df.columns:
                return

            # Only update if placeholders are visible to avoid overwriting profile metrics
            citations_placeholder = getattr(self, 'metrics_citations_value', None)
            hindex_placeholder = getattr(self, 'metrics_hindex_value', None)
            i10_placeholder = getattr(self, 'metrics_i10index_value', None)
            coauthors_widget = getattr(self, 'coauthors_list', None)

            citations_text = citations_placeholder.text() if citations_placeholder else '-'
            hindex_text = hindex_placeholder.text() if hindex_placeholder else '-'
            i10_text = i10_placeholder.text() if i10_placeholder else '-'
            coauthors_text = coauthors_widget.toPlainText() if coauthors_widget else ''

            should_update_numbers = (citations_text.strip() == '-') and (hindex_text.strip() == '-') and (i10_text.strip() == '-')
            should_update_coauthors = (coauthors_text.strip() == '')

            if not should_update_numbers and not should_update_coauthors:
                return

            # Compute citations metrics
            citations_series = pd.to_numeric(df.get('citations', pd.Series(dtype='int')), errors='coerce').fillna(0).astype(int)
            citations_list = citations_series.tolist()

            total_citations = int(citations_series.sum())
            citations_sorted = sorted(citations_list, reverse=True)
            h_index = 0
            for i, c in enumerate(citations_sorted, start=1):
                if c >= i:
                    h_index = i
                else:
                    break
            i10_index = int((citations_series >= 10).sum())

            metrics = {}
            if should_update_numbers:
                metrics.update({
                    'total_citations': total_citations,
                    'h_index': h_index,
                    'i10_index': i10_index
                })

            co_authors = []
            if should_update_coauthors and 'authors' in df.columns:
                try:
                    author_texts = df['authors'].fillna('').astype(str).tolist()
                    names = []
                    for text in author_texts:
                        text = text.replace('…', '').replace('...', '')
                        parts = re.split(r'[;,]', text)
                        for p in parts:
                            name = p.strip()
                            if not name:
                                continue
                            names.append(name)
                    # Remove the searched author if present
                    searched_author = ''
                    try:
                        searched_author = self.author_input.text().strip()
                    except Exception:
                        searched_author = ''
                    if searched_author:
                        names = [n for n in names if n.lower() != searched_author.lower()]
                    unique_names = sorted({n for n in names if len(n) > 1})
                    co_authors = unique_names[:100]
                    metrics['co_authors'] = co_authors
                except Exception:
                    pass

            if metrics:
                self.update_metrics(metrics)
        except Exception as e:
            try:
                self.log(f"Fallback metrics error: {e}")
            except Exception:
                pass

    def display_results(self, df):
        """Display results in table"""
        if not df.empty:
            model = PandasModel(df)
            self.table_view.setModel(model)
            
            # Auto-resize columns
            self.table_view.resizeColumnsToContents()
            
            # Set minimum column widths
            header = self.table_view.horizontalHeader()
            for i in range(model.columnCount()):
                header.setMinimumSectionSize(100)

            # Fallback: compute metrics from the table if worker didn't emit them
            try:
                self.update_metrics_from_df_fallback(df)
            except Exception as e:
                self.log(f"Fallback metrics compute failed: {e}")
            
            self.update_status(f"Displaying {len(df)} publications")
        else:
            self.update_status("No publications found")

    def handle_error(self, error_message):
        """Handle errors"""
        self.update_status(f"Error: {error_message}")
        QMessageBox.critical(self, "Error", error_message)

    def browse_csv_file(self):
        """Open file dialog to select CSV file"""
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Select CSV File",
            "",
            "CSV Files (*.csv);;All Files (*)"
        )
        
        if file_path:
            self.csv_file_input.setText(file_path)
            self.bulk_search_button.setEnabled(True)
            
            # Try to preview the CSV file
            try:
                authors = self.load_authors_from_csv(file_path)
                if authors:
                    self.log(f"CSV file loaded successfully: {len(authors)} authors found")
                    # Show first few authors as preview
                    preview = authors[:3]
                    preview_text = ", ".join([f"{a['name']} ({a['email']})" if a['email'] else a['name'] for a in preview])
                    if len(authors) > 3:
                        preview_text += f"... and {len(authors) - 3} more"
                    self.log(f"Preview: {preview_text}")
                else:
                    self.log("Warning: No authors found in CSV file")
                    self.bulk_search_button.setEnabled(False)
            except Exception as e:
                self.log(f"Error reading CSV file: {str(e)}")
                self.bulk_search_button.setEnabled(False)

    def load_authors_from_csv(self, file_path):
        """Load authors from CSV file with flexible column detection"""
        import csv
        authors = []
        encodings = ['utf-8', 'utf-8-sig', 'latin1', 'cp1252']
        
        for encoding in encodings:
            try:
                with open(file_path, 'r', encoding=encoding, newline='') as file:
                    # Try to detect delimiter
                    sample = file.read(1024)
                    file.seek(0)
                    
                    sniffer = csv.Sniffer()
                    delimiter = sniffer.sniff(sample).delimiter
                    
                    reader = csv.DictReader(file, delimiter=delimiter)
                    headers = [h.lower().strip() for h in reader.fieldnames]
                    
                    # Find author name column
                    author_col = None
                    for col in ['author', 'name', 'author_name', 'full_name', 'researcher', 'scientist']:
                        if col in headers:
                            author_col = col
                            break
                    
                    # If no standard column found, use first column
                    if not author_col and headers:
                        author_col = reader.fieldnames[0]
                        self.log(f"Using first column '{author_col}' as author names")
                    
                    # Find email column
                    email_col = None
                    for col in ['email', 'email_address', 'mail']:
                        if col in headers:
                            email_col = col
                            break
                    
                    # Read authors
                    for row in reader:
                        if author_col and row.get(author_col, '').strip():
                            author_name = row[author_col].strip()
                            email = row.get(email_col, '').strip() if email_col else ''
                            authors.append({
                                'name': author_name,
                                'email': email
                            })
                    
                    break  # Successfully read with this encoding
                    
            except (UnicodeDecodeError, UnicodeError):
                continue  # Try next encoding
            except Exception as e:
                self.log(f"Error reading CSV with {encoding}: {str(e)}")
                continue
        
        return authors

    def start_bulk_search(self):
        """Start bulk processing of authors from CSV"""
        if not self.csv_file_input.text():
            self.log("Please select a CSV file first")
            return
        
        try:
            authors = self.load_authors_from_csv(self.csv_file_input.text())
            if not authors:
                self.log("No authors found in CSV file")
                return
            
            # Get search parameters
            year_range = self.get_bulk_year_range()
            source = self.bulk_source_combo.currentText()
            
            # Setup UI for bulk processing
            self.bulk_search_button.setEnabled(False)
            self.stop_bulk_button.setEnabled(True)
            self.progress_bar.setVisible(True)
            self.progress_bar.setMaximum(len(authors))
            self.progress_bar.setValue(0)
            
            # Clear previous results
            self.clear_results()
            
            # Create and start CSV worker
            use_profile_scraping = self.use_profile_scraping.isChecked()
            use_browser_scraping = self.use_browser_scraping.isChecked()

            # Auto-enable ZenRows based on source selection; UI does not ask for key
            bulk_use_zenrows = self.source_implies_zenrows(source) and self.source_includes_scholar(source)
            bulk_zen_key = self.get_embedded_zenrows_key() if bulk_use_zenrows else None
            if bulk_use_zenrows and not bulk_zen_key:
                self.log("ZenRows selected for bulk but no embedded API key is set.")

            # Auto-enable Oxylabs based on source selection; UI does not ask for creds
            bulk_use_oxylabs = self.source_implies_oxylabs(source) and self.source_includes_scholar(source)
            bulk_ox_creds = self.get_embedded_oxylabs_creds() if bulk_use_oxylabs else None
            bulk_ox_user = bulk_ox_creds.get("username") if isinstance(bulk_ox_creds, dict) else None
            bulk_ox_pass = bulk_ox_creds.get("password") if isinstance(bulk_ox_creds, dict) else None
            if bulk_use_oxylabs and (not bulk_ox_user or not bulk_ox_pass):
                self.log("Oxylabs selected for bulk but no embedded credentials are set.")

            self.csv_worker = CSVBulkWorker(self.csv_file_input.text(), year_range, source, use_profile_scraping, use_browser_scraping, bulk_use_zenrows, bulk_zen_key, bulk_use_oxylabs, bulk_ox_user, bulk_ox_pass)
            self.csv_worker.progress_updated.connect(self.progress_bar.setValue)
            self.csv_worker.status_updated.connect(self.update_status)
            self.csv_worker.data_ready.connect(self.display_results)
            self.csv_worker.error_occurred.connect(self.handle_error)
            self.csv_worker.finished.connect(self.bulk_search_finished)
            
            self.csv_worker.start()
            self.log(f"Started bulk processing of {len(authors)} authors")
            
        except Exception as e:
            self.log(f"Error starting bulk search: {str(e)}")
            self.bulk_search_finished()

    def stop_bulk_search(self):
        """Stop the bulk processing"""
        if self.csv_worker and self.csv_worker.isRunning():
            self.csv_worker.terminate()
            self.csv_worker.wait()
            self.log("Bulk processing stopped")
            self.bulk_search_finished()

    def bulk_search_finished(self):
        """Handle bulk search completion"""
        self.bulk_search_button.setEnabled(True)
        self.stop_bulk_button.setEnabled(False)
        self.progress_bar.setVisible(False)
        self.update_status("Bulk search completed")
        self.log("Bulk processing finished")

    def get_bulk_year_range(self):
        """Get year range for bulk search"""
        from datetime import datetime
        year_text = self.bulk_year_combo.currentText()
        current_year = datetime.now().year
        
        if year_text == "All years":
            return None, None
        elif year_text == "Last year":
            return current_year - 1, current_year
        elif year_text == "Last 2 years":
            return current_year - 2, current_year
        elif year_text == "Last 5 years":
            return current_year - 5, current_year
        elif year_text == "Last 10 years":
            return current_year - 10, current_year
        
        return None, None

    def clear_results(self):
        """Clear the results table"""
        if hasattr(self, 'model') and self.model:
            self.model.clear()
            self.model.setHorizontalHeaderLabels([
                'Title', 'Authors', 'Year', 'Citations', 'Source', 'URL'
            ])

    def search_finished(self):
        """Re-enable search button when finished"""
        self.search_button.setEnabled(True)
        self.progress_bar.setVisible(False)
        self.worker = None

if __name__ == "__main__":
    app = QApplication(sys.argv)
    gui = PublicationScraperGUI()
    gui.show()
    sys.exit(app.exec_())
