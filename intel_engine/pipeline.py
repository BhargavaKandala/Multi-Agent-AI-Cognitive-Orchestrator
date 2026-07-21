import os
import requests
from dotenv import load_dotenv
from schema import ProcessedArticle

load_dotenv()

class DataPipeline:
    def __init__(self):
        self.api_key = os.getenv("NEWS_API_KEY")
        self.seen_urls = set()
#Input from user --> updatable
    def fetch_educational_news(self, query="education policy India", page_size=5):
        url = f"https://newsapi.org/v2/everything?q={query}&pageSize={page_size}&apiKey={self.api_key}"
        response = requests.get(url)
        if response.status_code != 200:
            print("Failed to fetch news data.")
            return []
        
        articles = response.json().get("articles", [])
        processed_articles = []

        for art in articles:
            art_url = art.get("url")
            # Step 2: Basic Deduplication
            if art_url in self.seen_urls or not art.get("content"):
                continue
            
            self.seen_urls.add(art_url)
            
            # Step 2: Text Cleaning / Basic Structuring
            clean_content = art.get("content").split("[+")[0] # Strip trailing API snippet counters
            
            processed_articles.append(ProcessedArticle(
                title=art.get("title", "No Title"),
                source=art.get("source", {}).get("name", "Unknown Source"),
                url=art_url,
                published_at=art.get("publishedAt", ""),
                content=clean_content
            ))
            
        return processed_articles