"""
Enhanced vote scraper with advanced error handling, retry logic, and analytics
"""

import re
import asyncio
import aiohttp
from bs4 import BeautifulSoup
from typing import Optional, Dict, Tuple
from datetime import datetime
import logging

from config import BOT_NAME, VOTE_SITES

try:
    from playwright.async_api import async_playwright
except ImportError:
    async_playwright = None

logger = logging.getLogger(BOT_NAME)

class AdvancedVoteScraper:
    """Advanced vote scraper with multiple strategies and analytics"""
    
    def __init__(self):
        self.session: Optional[aiohttp.ClientSession] = None
        self.playwright = None
        self.browser = None
        self.last_successful_counts = {}
        self.scrape_attempts = {}
        self.consecutive_failures = {}
        self.stale_sites = set()
        self.scrape_history = []  # Track all scrape attempts
        self.site_health = {}  # Track site health metrics
        
        # Initialize tracking
        for site in VOTE_SITES:
            name = site["name"]
            self.scrape_attempts[name] = {"success": 0, "fail": 0, "playwright": 0}
            self.consecutive_failures[name] = 0
            self.site_health[name] = {
                "uptime": 100.0,
                "avg_response_time": 0,
                "last_success": None,
                "last_attempt": None,
                "total_scrapes": 0,
                "successful_scrapes": 0
            }
    
    async def start(self):
        """Initialize HTTP session and optional browser fallback."""
        self.session = aiohttp.ClientSession(
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9",
            }
        )
        if async_playwright is None:
            logger.info("Playwright is not installed; browser fallback is disabled")
            return

        try:
            self.playwright = await async_playwright().start()
            self.browser = await self.playwright.chromium.launch(headless=True)
            logger.info("Playwright browser fallback is ready")
        except Exception as e:
            logger.warning(f"Could not start Playwright browser fallback: {e}")
            if self.playwright:
                await self.playwright.stop()
                self.playwright = None
    
    async def close(self):
        """Close HTTP session and optional browser."""
        if self.session:
            await self.session.close()
            self.session = None
        if self.browser:
            await self.browser.close()
            self.browser = None
        if self.playwright:
            await self.playwright.stop()
            self.playwright = None

    @staticmethod
    def _parse_count(text: str) -> Optional[int]:
        """Parse plain or thousands-separated counts without truncating digits."""
        match = re.search(r"(?<!\d)(\d{1,3}(?:,\d{3})+|\d+)(?!\d)", text)
        if not match:
            return None
        return int(match.group(1).replace(",", ""))
    
    def _validate_vote_count(self, name: str, count: int, previous: Optional[int] = None) -> bool:
        """Validate vote count with advanced checks"""
        if count < 0:
            logger.warning(f"{name}: Invalid vote count {count} (negative)")
            return False
        
        if count > 1000000:
            logger.warning(f"{name}: Suspicious vote count {count} (too large)")
            return False
        
        # Check for suspicious jumps
        if previous is not None:
            diff = abs(count - previous)
            if diff > 100:
                logger.warning(f"{name}: Suspicious vote jump: {previous} -> {count} (diff: {diff})")
        
        return True
    
    def _extract_with_beautifulsoup(self, html: str, site_name: str) -> Optional[int]:
        """Extract vote count using BeautifulSoup"""
        try:
            soup = BeautifulSoup(html, 'html.parser')
            
            # Minecraft-MP
            if site_name == "Minecraft-MP":
                for row in soup.find_all('tr'):
                    strong_tag = row.find('strong')
                    if strong_tag and 'Vote(s)' in strong_tag.get_text():
                        tds = row.find_all('td')
                        if len(tds) >= 2:
                            vote_text = tds[1].get_text().strip()
                            count = self._parse_count(vote_text)
                            if count is not None:
                                return count
            
            # MinecraftServers.org
            elif site_name == "MinecraftServers.org":
                for row in soup.find_all('div', class_='row'):
                    cols = row.find_all('div', recursive=False)
                    if len(cols) >= 2:
                        label = cols[0].get_text().strip()
                        if label == "Votes":
                            vote_text = cols[1].get_text().strip()
                            count = self._parse_count(vote_text)
                            if count is not None:
                                return count
            
            # Minecraft-Server-List
            elif site_name == "Minecraft-Server-List":
                text = soup.get_text()
                match = re.search(r'([\d,]+)\s+Players have voted', text, re.IGNORECASE)
                if match:
                    return self._parse_count(match.group(1))
                
                match = re.search(r'<b>([\d,]+)\s+Votes\s*-\s*All time</b>', html, re.IGNORECASE)
                if match:
                    return self._parse_count(match.group(1))
            
            return None
            
        except Exception as e:
            logger.error(f"{site_name}: BeautifulSoup extraction error - {e}")
            return None
    
    def _extract_with_regex(self, html: str, site: dict) -> Optional[int]:
        """Extract vote count using regex patterns"""
        for pattern in site.get("fallback_patterns", []):
            try:
                match = re.search(pattern, html, re.IGNORECASE | re.DOTALL)
                if match:
                    count = self._parse_count(match.group(1))
                    if count is not None:
                        return count
            except Exception as e:
                logger.debug(f"{site['name']}: Regex pattern failed - {e}")
                continue
        return None
    
    async def scrape_site(self, site: dict, max_retries: int = 1) -> Tuple[str, Optional[int]]:
        """Scrape a single site with advanced retry logic"""
        name = site["name"]
        url = site["url"]
        if not self.session:
            await self.start()
        
        # Update health tracking
        self.site_health[name]["total_scrapes"] += 1
        
        for attempt in range(max_retries + 1):
            try:
                html = await self._fetch_with_aiohttp(url, name)
                if html:
                    count = self._extract_with_beautifulsoup(html, name)
                    if count is None:
                        count = self._extract_with_regex(html, site)
                    if count is not None and self._validate_vote_count(
                        name, count, self.last_successful_counts.get(name)
                    ):
                        logger.info(f"{name}: Found {count} votes (HTTP)")
                        self._record_success(name, count)
                        return name, count

                    logger.warning(
                        f"{name}: Could not extract vote count "
                        f"(attempt {attempt + 1}/{max_retries + 1})"
                    )
                else:
                    logger.warning(f"{name}: No page content (attempt {attempt + 1}/{max_retries + 1})")

            except Exception as e:
                logger.error(f"{name}: Scrape error (attempt {attempt + 1}/{max_retries + 1}) - {e}")
            
            if attempt < max_retries:
                wait_time = min(2 ** attempt, 10)
                await asyncio.sleep(wait_time)

        count = await self._extract_with_playwright(url, name)
        if count is not None and self._validate_vote_count(
            name, count, self.last_successful_counts.get(name)
        ):
            logger.info(f"{name}: Found {count} votes (Playwright)")
            self._record_success(name, count, method="playwright")
            return name, count

        self._record_failure(name)
        return self._get_cached_or_none(name)
    
    async def _extract_with_playwright(self, url: str, name: str) -> Optional[int]:
        """Render a page as a final fallback when static HTML is insufficient."""
        if not self.browser:
            return None

        page = None
        try:
            page = await self.browser.new_page()
            await page.goto(url, wait_until="domcontentloaded", timeout=15000)
            html = await page.content()
            count = self._extract_with_beautifulsoup(html, name)
            if count is None:
                site = next((item for item in VOTE_SITES if item["name"] == name), None)
                if site:
                    count = self._extract_with_regex(html, site)
            return count
        except Exception as e:
            logger.warning(f"{name}: Browser fallback failed: {e}")
            return None
        finally:
            if page:
                try:
                    await page.close()
                except Exception as e:
                    logger.warning(f"{name}: Could not close browser page: {e}")

    def _record_success(self, name: str, count: int, method: str = "http"):
        """Record successful scrape"""
        now = datetime.now()
        self.last_successful_counts[name] = count
        self.scrape_attempts[name]["success"] += 1
        if method == "playwright":
            self.scrape_attempts[name]["playwright"] += 1
        self.consecutive_failures[name] = 0
        self.stale_sites.discard(name)
        self.site_health[name]["successful_scrapes"] += 1
        self.site_health[name]["last_success"] = now.isoformat()
        self.site_health[name]["last_attempt"] = now.isoformat()
        
        # Calculate uptime
        total = self.site_health[name]["total_scrapes"]
        successful = self.site_health[name]["successful_scrapes"]
        self.site_health[name]["uptime"] = (successful / total * 100) if total > 0 else 100.0
        
        # Record in history
        self.scrape_history.append({
            "timestamp": now.isoformat(),
            "site": name,
            "success": True,
            "count": count
        })
        
        # Keep only last 1000 entries
        if len(self.scrape_history) > 1000:
            self.scrape_history = self.scrape_history[-1000:]
    
    def _record_failure(self, name: str):
        """Record failed scrape"""
        now = datetime.now()
        self.scrape_attempts[name]["fail"] += 1
        self.consecutive_failures[name] += 1
        self.stale_sites.add(name)
        self.site_health[name]["last_attempt"] = now.isoformat()
        
        # Record in history
        self.scrape_history.append({
            "timestamp": now.isoformat(),
            "site": name,
            "success": False,
            "count": None
        })
        total = self.site_health[name]["total_scrapes"]
        successful = self.site_health[name]["successful_scrapes"]
        self.site_health[name]["uptime"] = (successful / total * 100) if total > 0 else 100.0
        if self.consecutive_failures[name] >= 5:
            logger.error(
                f"{name}: {self.consecutive_failures[name]} consecutive scrape failures"
            )
        
        # Keep only last 1000 entries
        if len(self.scrape_history) > 1000:
            self.scrape_history = self.scrape_history[-1000:]
    
    async def _fetch_with_aiohttp(self, url: str, name: str) -> Optional[str]:
        """Fetch HTML using aiohttp"""
        if not self.session:
            return None
        try:
            async with self.session.get(url, timeout=aiohttp.ClientTimeout(total=12)) as resp:
                if resp.status != 200:
                    logger.warning(f"{name}: HTTP {resp.status}")
                    return None
                return await resp.text()
        except asyncio.TimeoutError:
            logger.warning(f"{name}: Request timed out")
            return None
        except Exception as e:
            logger.error(f"{name}: Fetch error - {e}")
            return None
    
    def _get_cached_or_none(self, name: str) -> Tuple[str, Optional[int]]:
        """Return cached value or None"""
        if name in self.last_successful_counts:
            logger.info(f"{name}: Using cached value {self.last_successful_counts[name]}")
            return name, self.last_successful_counts[name]
        logger.warning(f"{name}: No cached value available")
        return name, None
    
    async def scrape_all(self) -> Tuple[Dict[str, Optional[int]], int]:
        """Scrape configured sites concurrently and return their counts."""
        if not self.session:
            await self.start()
        results = await asyncio.gather(
            *(self.scrape_site(site) for site in VOTE_SITES)
        )
        counts = dict(results)
        total = sum(count for count in counts.values() if count is not None)
        
        logger.info(f"Scrape complete: {counts} | Total: {total}")
        return counts, total
    
    def get_stats(self) -> dict:
        """Get scraper statistics"""
        return {
            "last_successful_counts": self.last_successful_counts.copy(),
            "scrape_attempts": self.scrape_attempts.copy(),
            "consecutive_failures": self.consecutive_failures.copy(),
            "stale_sites": sorted(self.stale_sites),
            "site_health": self.site_health.copy(),
            "browser_available": self.browser is not None,
            "recent_history": self.scrape_history[-10:] if self.scrape_history else []
        }
    
    def get_site_health(self, name: str) -> dict:
        """Get health metrics for a specific site"""
        return self.site_health.get(name, {})
    
    def get_voting_rate(self, history: list) -> Optional[float]:
        """Calculate current voting rate in votes per hour"""
        if len(history) < 2:
            return None
        
        recent = history[-10:]
        if len(recent) < 2:
            return None
        
        first_time = recent[0]["timestamp"]
        first_votes = recent[0]["total"]
        last_time = recent[-1]["timestamp"]
        last_votes = recent[-1]["total"]
        
        time_diff_hours = (last_time - first_time) / 3600
        vote_diff = last_votes - first_votes
        
        if time_diff_hours <= 0 or vote_diff <= 0:
            return None
        
        return vote_diff / time_diff_hours
    
    def estimate_completion(self, history: list, remaining: int) -> Optional[str]:
        """Estimate time to completion"""
        if len(history) < 2:
            return None
        
        recent = history[-10:]
        if len(recent) < 2:
            return None
        
        first_time = recent[0]["timestamp"]
        first_votes = recent[0]["total"]
        last_time = recent[-1]["timestamp"]
        last_votes = recent[-1]["total"]
        
        time_diff = last_time - first_time
        vote_diff = last_votes - first_votes
        
        if time_diff <= 0 or vote_diff <= 0:
            return None
        
        votes_per_second = vote_diff / time_diff
        seconds_to_complete = remaining / votes_per_second
        
        if seconds_to_complete < 60:
            return f"~{int(seconds_to_complete)}s"
        elif seconds_to_complete < 3600:
            return f"~{int(seconds_to_complete / 60)}m"
        else:
            return f"~{seconds_to_complete / 3600:.1f}h"
