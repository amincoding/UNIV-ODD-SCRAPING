"""
Advanced Browser Session Manager for Google Scholar Scraping
Implements stealth browsing with anti-detection techniques to combat rate limiting
"""

import time
import random
import json
import os
from typing import Optional, Dict, List
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.chrome.options import Options
from selenium.common.exceptions import TimeoutException, NoSuchElementException
import undetected_chromedriver as uc
from fake_useragent import UserAgent
from bs4 import BeautifulSoup


class StealthBrowserManager:
    """
    Advanced browser manager with anti-detection capabilities for Google Scholar scraping
    """
    
    def __init__(self, headless: bool = False, proxy: Optional[str] = None):
        self.driver: Optional[webdriver.Chrome] = None
        self.headless = headless
        self.proxy = proxy
        # Initialize user agent with offline-safe fallback
        try:
            self.ua = UserAgent()
            self.ua_random = self.ua.random
        except Exception:
            self.ua = None
            self.ua_random = random.choice([
                'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36',
                'Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:122.0) Gecko/20100101 Firefox/122.0',
                'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.2 Safari/605.1.15',
                'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36',
                'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Edge/121.0.0.0 Safari/537.36'
            ])
        self.session_cookies = {}
        self.request_count = 0
        self.last_request_time = 0
        self.min_delay = 2
        self.max_delay = 5
        
    def setup_stealth_browser(self) -> webdriver.Chrome:
        """
        Setup Chrome browser with advanced stealth configuration
        """
        try:
            # Use undetected-chromedriver for better stealth
            options = uc.ChromeOptions()
            
            # Basic stealth options
            if self.headless:
                options.add_argument('--headless=new')
            
            # Anti-detection arguments
            options.add_argument('--no-sandbox')
            options.add_argument('--disable-dev-shm-usage')
            options.add_argument('--disable-blink-features=AutomationControlled')
            # Note: some uc versions reject experimental options; rely on flags only
            
            # Realistic window size and user agent
            options.add_argument('--window-size=1920,1080')
            options.add_argument(f'--user-agent={self.ua_random}')
            
            # Memory and performance optimizations
            options.add_argument('--disable-extensions')
            options.add_argument('--disable-plugins')
            options.add_argument('--disable-images')
            
            # Privacy and security
            options.add_argument('--disable-web-security')
            options.add_argument('--disable-features=VizDisplayCompositor')
            options.add_argument('--disable-background-timer-throttling')
            options.add_argument('--disable-backgrounding-occluded-windows')
            options.add_argument('--disable-renderer-backgrounding')
            
            # Proxy configuration if provided
            if self.proxy:
                options.add_argument(f'--proxy-server={self.proxy}')
            
            # Create driver with stealth capabilities
            self.driver = uc.Chrome(options=options, version_main=None)
            
            # Execute stealth scripts
            self.driver.execute_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
            self.driver.execute_cdp_cmd('Network.setUserAgentOverride', {
                "userAgent": self.ua_random
            })
            
            # Set realistic viewport
            self.driver.set_window_size(1920, 1080)
            
            return self.driver
            
        except Exception as e:
            print(f"Error setting up stealth browser: {e}")
            raise
    
    def human_like_delay(self, min_delay: Optional[float] = None, max_delay: Optional[float] = None):
        """
        Implement human-like delays between requests
        """
        min_d = min_delay or self.min_delay
        max_d = max_delay or self.max_delay
        
        # Exponential backoff based on request count
        if self.request_count > 10:
            min_d *= 1.5
            max_d *= 2
        elif self.request_count > 20:
            min_d *= 2
            max_d *= 3
            
        delay = random.uniform(min_d, max_d)
        time.sleep(delay)
        
    def simulate_human_behavior(self):
        """
        Simulate realistic human browsing behavior
        """
        try:
            # Anchor movements to the body element to avoid out-of-bounds
            body = None
            try:
                body = self.driver.find_element(By.TAG_NAME, 'body')
            except Exception:
                pass

            actions = ActionChains(self.driver)

            # Gentle, small movements within viewport to reduce errors
            move_count = random.randint(1, 2)
            for _ in range(move_count):
                x = random.randint(5, 60)
                y = random.randint(5, 40)
                if body:
                    actions.move_to_element_with_offset(body, x, y)
                else:
                    # Fallback: very small relative moves to minimize risk
                    actions.move_by_offset(1, 1)
                actions.pause(random.uniform(0.1, 0.3))
            actions.perform()

            # Random scroll behavior kept conservative
            scroll_pause = random.uniform(0.5, 1.5)
            scroll_height = random.randint(80, 240)
            self.driver.execute_script(f"window.scrollBy(0, {scroll_height});")
            time.sleep(scroll_pause)
        except Exception as e:
            print(f"Error simulating human behavior: {e}")

    def get_page_with_stealth(self, url: str, wait_for_element: Optional[str] = None, timeout: int = 10) -> BeautifulSoup:
        """
        Navigate to a page with stealth techniques and return BeautifulSoup object
        """
        try:
            if not self.driver:
                self.setup_stealth_browser()
            
            # Implement rate limiting
            current_time = time.time()
            if current_time - self.last_request_time < self.min_delay:
                self.human_like_delay()
            
            self.last_request_time = current_time
            self.request_count += 1
            
            # Navigate to page
            self.driver.get(url)
            
            # Wait for page to load
            if wait_for_element:
                try:
                    WebDriverWait(self.driver, timeout).until(
                        EC.presence_of_element_located((By.CSS_SELECTOR, wait_for_element))
                    )
                except TimeoutException:
                    print(f"Timeout waiting for element: {wait_for_element}")
            else:
                time.sleep(random.uniform(2, 4))
            
            # Simulate human behavior
            self.simulate_human_behavior()
            
            # Get page source and return BeautifulSoup
            page_source = self.driver.page_source
            return BeautifulSoup(page_source, 'html.parser')
            
        except Exception as e:
            print(f"Error getting page with stealth: {e}")
            raise
    
    def click_element_human_like(self, element_selector: str, timeout: int = 10) -> bool:
        """
        Click an element with human-like behavior
        """
        try:
            element = WebDriverWait(self.driver, timeout).until(
                EC.element_to_be_clickable((By.CSS_SELECTOR, element_selector))
            )
            
            # Scroll element into view
            self.driver.execute_script("arguments[0].scrollIntoView(true);", element)
            time.sleep(random.uniform(0.5, 1.5))
            
            # Move to element and click
            actions = ActionChains(self.driver)
            actions.move_to_element(element)
            actions.pause(random.uniform(0.2, 0.8))
            actions.click()
            actions.perform()
            
            time.sleep(random.uniform(1, 2))
            return True
            
        except Exception as e:
            print(f"Error clicking element {element_selector}: {e}")
            return False
    
    def handle_captcha_detection(self) -> bool:
        """
        Detect and handle CAPTCHA challenges
        """
        try:
            soup = BeautifulSoup(self.driver.page_source, 'html.parser')
            
            # Check for common CAPTCHA indicators
            captcha_indicators = [
                'captcha', 'recaptcha', 'verification', 'robot',
                'unusual traffic', 'automated requests'
            ]
            
            page_text = soup.get_text().lower()
            for indicator in captcha_indicators:
                if indicator in page_text:
                    print(f"CAPTCHA detected: {indicator}")
                    
                    # Wait longer and try to solve automatically
                    time.sleep(random.uniform(10, 20))
                    
                    # Try to find and click "I'm not a robot" checkbox
                    try:
                        checkbox = self.driver.find_element(By.CSS_SELECTOR, 'input[type="checkbox"]')
                        if checkbox:
                            self.click_element_human_like('input[type="checkbox"]')
                            time.sleep(random.uniform(5, 10))
                    except:
                        pass
                    
                    return True
            
            return False
            
        except Exception as e:
            print(f"Error handling CAPTCHA: {e}")
            return False
    
    def save_session(self, filename: str = "browser_session.json"):
        """
        Save browser session cookies and state
        """
        try:
            if self.driver:
                cookies = self.driver.get_cookies()
                session_data = {
                    'cookies': cookies,
                    'current_url': self.driver.current_url,
                    'user_agent': self.driver.execute_script("return navigator.userAgent;")
                }
                
                with open(filename, 'w') as f:
                    json.dump(session_data, f, indent=2)
                    
                print(f"Session saved to {filename}")
                
        except Exception as e:
            print(f"Error saving session: {e}")
    
    def load_session(self, filename: str = "browser_session.json"):
        """
        Load browser session cookies and state
        """
        try:
            if os.path.exists(filename):
                with open(filename, 'r') as f:
                    session_data = json.load(f)
                
                if self.driver and 'cookies' in session_data:
                    # Navigate to domain first
                    self.driver.get("https://scholar.google.com")
                    
                    # Add cookies
                    for cookie in session_data['cookies']:
                        try:
                            self.driver.add_cookie(cookie)
                        except Exception as e:
                            print(f"Error adding cookie: {e}")
                    
                    print(f"Session loaded from {filename}")
                    return True
            
            return False
            
        except Exception as e:
            print(f"Error loading session: {e}")
            return False
    
    def close(self):
        """
        Clean up browser resources
        """
        try:
            if self.driver:
                self.save_session()
                self.driver.quit()
                self.driver = None
                print("Browser session closed")
                
        except Exception as e:
            print(f"Error closing browser: {e}")
    
    def __enter__(self):
        """Context manager entry"""
        self.setup_stealth_browser()
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit"""
        self.close()


class GoogleScholarBrowserScraper:
    """
    Specialized Google Scholar scraper using stealth browser
    """
    
    def __init__(self, headless: bool = False):
        self.browser_manager = StealthBrowserManager(headless=headless)
        self.base_url = "https://scholar.google.com"
        
    def search_author_profile(self, author_name: str) -> Optional[str]:
        """
        Search for author's Google Scholar profile using a virtual browser.
        Tries Scholar's author search first, then falls back to Google search.
        """
        try:
            # Setup browser if not already done
            if not self.browser_manager.driver:
                self.browser_manager.setup_stealth_browser()

            # Load existing session if available
            self.browser_manager.load_session()

            # 1) Direct Scholar author search (more reliable than generic Google search)
            authors_url = (
                f"https://scholar.google.com/citations?view_op=search_authors&mauthors={author_name.replace(' ', '+')}&hl=en"
            )
            soup = self.browser_manager.get_page_with_stealth(authors_url, 'div.gs_ai_t')

            # Handle CAPTCHA if present and retry
            if self.browser_manager.handle_captcha_detection():
                soup = self.browser_manager.get_page_with_stealth(authors_url, 'div.gs_ai_t')

            # Attempt to extract first matching author profile link
            candidate_link = None
            for card in soup.select('div.gs_ai_t'):
                name_anchor = card.select_one('a.gs_ai_name')
                if not name_anchor:
                    continue
                name_text = name_anchor.get_text().strip()
                href = name_anchor.get('href', '')
                if href and '/citations?user=' in href:
                    # Prefer exact match on name when possible
                    if name_text.lower() == author_name.lower():
                        candidate_link = href
                        break
                    # Otherwise keep the first candidate and continue in case an exact match appears later
                    if not candidate_link:
                        candidate_link = href

            if candidate_link:
                profile_url = f"{self.base_url}{candidate_link}"
                print(f"Found Scholar profile via authors search: {profile_url}")
                return profile_url

            # 2) Fallback: Google search for the Scholar profile
            search_query = f"{author_name} google scholar"
            google_url = f"https://www.google.com/search?q={search_query.replace(' ', '+')}"

            soup = self.browser_manager.get_page_with_stealth(google_url, 'div[data-ved]')

            if self.browser_manager.handle_captcha_detection():
                soup = self.browser_manager.get_page_with_stealth(google_url, 'div[data-ved]')

            links = soup.find_all('a', href=True)
            for link in links:
                href = link.get('href', '')
                if 'scholar.google.com/citations?user=' in href:
                    # Extract clean URL
                    if href.startswith('/url?q='):
                        profile_url = href.split('/url?q=')[1].split('&')[0]
                    else:
                        profile_url = href
                    print(f"Found Scholar profile via Google: {profile_url}")
                    return profile_url

            return None

        except Exception as e:
            print(f"Error searching for author profile: {e}")
            return None
    
    def scrape_profile_data(self, profile_url: str) -> Dict:
        """
        Scrape comprehensive data from Google Scholar profile
        """
        try:
            soup = self.browser_manager.get_page_with_stealth(profile_url, '#gsc_prf_in')
            
            # Check for CAPTCHA
            if self.browser_manager.handle_captcha_detection():
                soup = self.browser_manager.get_page_with_stealth(profile_url, '#gsc_prf_in')
            
            profile_data = {
                'name': '',
                'affiliation': '',
                'domain': '',
                'h_index': 0,
                'i10_index': 0,
                'total_citations': 0,
                'co_authors': [],
                'publications': []
            }
            
            # Extract profile information
            name_elem = soup.find('div', {'id': 'gsc_prf_in'})
            if name_elem:
                profile_data['name'] = name_elem.get_text().strip()
            
            # Extract affiliation and domain
            affiliation_elem = soup.find('div', class_='gsc_prf_il')
            if affiliation_elem:
                affiliation_text = affiliation_elem.get_text().strip()
                lines = affiliation_text.split('\n')
                if len(lines) >= 1:
                    profile_data['affiliation'] = lines[0].strip()
                if len(lines) >= 2:
                    profile_data['domain'] = lines[1].strip()

            # Extract co-authors list
            co_section = soup.find('div', id='gsc_rsb_co')
            if co_section:
                names = []
                for a in co_section.find_all('a', class_='gsc_rsb_aa'):
                    name = a.get_text().strip()
                    if name:
                        names.append(name)
                profile_data['co_authors'] = names
            
            # Extract citation metrics (All and Since N)
            citation_table = soup.find('table', {'id': 'gsc_rsb_st'})
            if citation_table:
                # Read header to capture the "Since" label (e.g., "Since 2020")
                header_row = citation_table.find('tr')
                since_label = None
                if header_row:
                    headers = [th.get_text().strip() for th in header_row.find_all('th')]
                    if len(headers) >= 3:
                        since_label = headers[2]
                profile_data['since_label'] = since_label or 'Since N'

                # Process metric rows (Citations, h-index, i10-index)
                for row in citation_table.find_all('tr')[1:]:  # skip header
                    cells = row.find_all('td')
                    if len(cells) >= 2:
                        metric_name = cells[0].get_text().strip()
                        all_val_text = cells[1].get_text().strip()
                        since_val_text = cells[2].get_text().strip() if len(cells) >= 3 else '0'
                        
                        def to_int_safe(s):
                            try:
                                return int(s)
                            except:
                                return 0
                        all_val = to_int_safe(all_val_text)
                        since_val = to_int_safe(since_val_text)

                        if metric_name.lower().startswith('citations'):
                            profile_data['total_citations'] = all_val
                            profile_data['total_citations_since'] = since_val
                        elif metric_name.lower().startswith('h-index') or 'h-index' in metric_name:
                            profile_data['h_index'] = all_val
                            profile_data['h_index_since'] = since_val
                        elif metric_name.lower().startswith('i10-index') or 'i10-index' in metric_name:
                            profile_data['i10_index'] = all_val
                            profile_data['i10_index_since'] = since_val

            # Load full publications list by clicking "Show more" on the rendered page
            try:
                max_clicks = 20
                for _ in range(max_clicks):
                    try:
                        btn = self.browser_manager.driver.find_element(By.ID, 'gsc_bpf_more')
                        # Stop if button is disabled or not visible
                        aria_disabled = (btn.get_attribute('aria-disabled') or '').lower()
                        if aria_disabled == 'true' or not btn.is_displayed() or not btn.is_enabled():
                            break
                        # Click using human-like interaction
                        self.browser_manager.click_element_human_like('#gsc_bpf_more')
                        self.browser_manager.human_like_delay(0.8, 1.8)
                    except Exception:
                        break
                # Refresh soup from the fully rendered page source
                from bs4 import BeautifulSoup as _BS
                soup = _BS(self.browser_manager.driver.page_source, 'html.parser')
            except Exception:
                pass
            
            # Extract publications
            publications = self.extract_publications_from_profile(soup, profile_data)
            profile_data['publications'] = publications
            
            return profile_data
            
        except Exception as e:
            print(f"Error scraping profile data: {e}")
            return {}
    
    def extract_publications_from_profile(self, soup: BeautifulSoup, profile_data: Dict) -> List[Dict]:
        """
        Extract publications from the profile page
        """
        publications = []
        
        try:
            # Find publication table
            pub_table = soup.find('table', {'id': 'gsc_a_t'})
            if not pub_table:
                return publications
            
            rows = pub_table.find_all('tr', class_='gsc_a_tr')
            
            for row in rows:
                try:
                    pub_data = {
                        'title': '',
                        'authors': profile_data.get('name', ''),
                        'venue': '',
                        'year': '',
                        'citations': 0,
                        'url': '',
                        'abstract': '',
                        'h_index': profile_data.get('h_index', 0),
                        'total_citations': profile_data.get('total_citations', 0),
                        'domain': profile_data.get('domain', ''),
                        'affiliation': profile_data.get('affiliation', '')
                    }
                    
                    # Extract title and URL
                    title_cell = row.find('td', class_='gsc_a_t')
                    if title_cell:
                        title_link = title_cell.find('a')
                        if title_link:
                            pub_data['title'] = title_link.get_text().strip()
                            pub_data['url'] = f"https://scholar.google.com{title_link.get('href', '')}"
                        
                        # Extract authors and venue
                        author_venue = title_cell.find('div', class_='gs_gray')
                        if author_venue:
                            author_venue_text = author_venue.get_text().strip()
                            # Try to separate authors and venue
                            if ' - ' in author_venue_text:
                                parts = author_venue_text.split(' - ', 1)
                                pub_data['authors'] = parts[0].strip()
                                pub_data['venue'] = parts[1].strip()
                            else:
                                pub_data['authors'] = author_venue_text
                    
                    # Extract year
                    year_cell = row.find('td', class_='gsc_a_y')
                    if year_cell:
                        year_text = year_cell.get_text().strip()
                        if year_text.isdigit():
                            pub_data['year'] = int(year_text)
                    
                    # Extract citations
                    citation_cell = row.find('td', class_='gsc_a_c')
                    if citation_cell:
                        citation_link = citation_cell.find('a')
                        if citation_link:
                            citation_text = citation_link.get_text().strip()
                            if citation_text.isdigit():
                                pub_data['citations'] = int(citation_text)
                    
                    if pub_data['title']:
                        publications.append(pub_data)
                        
                except Exception as e:
                    print(f"Error extracting publication: {e}")
                    continue
            
            return publications
            
        except Exception as e:
            print(f"Error extracting publications: {e}")
            return publications
    
    def close(self):
        """Close browser session"""
        self.browser_manager.close()