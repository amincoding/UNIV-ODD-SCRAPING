import http.client
import json
import re

def extract_serpapi_scholar_data(result, source):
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
        print(f"Error extracting Serper Scholar data: {str(e)}")
        return None

def test_improved_extraction():
    """Test the improved data extraction with real Serper Scholar API data"""
    
    conn = http.client.HTTPSConnection("google.serper.dev")
    
    payload = json.dumps({
        "q": "amin abdedaiem",
        "gl": "us",
        "num": 5
    })
    
    headers = {
        'X-API-KEY': 'cfa83b9d3263f51e2bf9223a8bbe38f806e73687',
        'Content-Type': 'application/json'
    }
    
    try:
        conn.request("POST", "/scholar", payload, headers)
        res = conn.getresponse()
        data = res.read()
        
        if res.status == 200:
            response_data = json.loads(data.decode("utf-8"))
            
            print("=== TESTING IMPROVED DATA EXTRACTION ===")
            
            if 'organic' in response_data:
                organic_results = response_data['organic']
                print(f"Processing {len(organic_results)} results...\n")
                
                for i, result in enumerate(organic_results):
                    print(f"=== RESULT {i+1} ===")
                    print(f"Raw data: {result}")
                    
                    # Test our improved extraction
                    extracted = extract_serpapi_scholar_data(result, "Serper Scholar API")
                    
                    if extracted:
                        print(f"\nExtracted data:")
                        print(f"  Title: {extracted['title']}")
                        print(f"  Authors: {extracted['authors']}")
                        print(f"  Venue: {extracted['venue']}")
                        print(f"  Year: {extracted['year']}")
                        print(f"  Citations: {extracted['citations']}")
                        print(f"  Abstract: {extracted['abstract'][:100]}...")
                        print(f"  URL: {extracted['url']}")
                    else:
                        print("  Failed to extract data")
                    
                    print("-" * 80)
                    
        else:
            print(f"Error: HTTP {res.status}")
            print(f"Response: {data.decode('utf-8')}")
            
    except Exception as e:
        print(f"Error: {str(e)}")
    finally:
        conn.close()

if __name__ == "__main__":
    test_improved_extraction()