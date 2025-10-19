import http.client
import json

def test_serper_scholar_api():
    """Test Serper Scholar API to understand response structure"""
    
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
            
            print("=== SERPER SCHOLAR API RESPONSE STRUCTURE ===")
            print(f"Status: {res.status}")
            print(f"Response keys: {list(response_data.keys())}")
            
            if 'organic' in response_data:
                organic_results = response_data['organic']
                print(f"\nNumber of organic results: {len(organic_results)}")
                
                if organic_results:
                    print("\n=== FIRST RESULT STRUCTURE ===")
                    first_result = organic_results[0]
                    print(f"Available fields: {list(first_result.keys())}")
                    
                    print("\n=== FIRST RESULT DATA ===")
                    for key, value in first_result.items():
                        print(f"{key}: {value}")
                    
                    print("\n=== ALL RESULTS SUMMARY ===")
                    for i, result in enumerate(organic_results):
                        title = result.get('title', 'No title')
                        authors = result.get('authors', 'No authors')
                        citations = result.get('citations', 'No citations')
                        year = result.get('year', 'No year')
                        venue = result.get('venue', 'No venue')
                        
                        print(f"\nResult {i+1}:")
                        print(f"  Title: {title}")
                        print(f"  Authors: {authors}")
                        print(f"  Citations: {citations}")
                        print(f"  Year: {year}")
                        print(f"  Venue: {venue}")
                        print(f"  All fields: {list(result.keys())}")
            
            # Check for other possible result types
            for key in response_data.keys():
                if key != 'organic':
                    print(f"\n=== {key.upper()} SECTION ===")
                    print(f"Content: {response_data[key]}")
                    
        else:
            print(f"Error: HTTP {res.status}")
            print(f"Response: {data.decode('utf-8')}")
            
    except Exception as e:
        print(f"Error: {str(e)}")
    finally:
        conn.close()

if __name__ == "__main__":
    test_serper_scholar_api()