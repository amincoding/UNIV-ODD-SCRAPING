# Example outline for scraping Google Scholar with scholarly
from scholarly import scholarly
def get_scholar_pubs(author_name):
    # Search for author and get their profile
    search_query = scholarly.search_author(author_name)
    author = next(search_query, None)
    if author:
        author_filled = scholarly.fill(author)  # fetch all data
        pubs = author_filled.get('publications', [])
        # Filter publications by year and extract needed info
        results = []
        for pub in pubs:
            pub_data = scholarly.fill(pub)  # get full pub info including citations
            title = pub_data['bib']['title']
            year = pub_data['bib'].get('pub_year', '')
            citations = pub_data.get('num_citations', 0)
            journal = pub_data['bib'].get('journal', '') or pub_data['bib'].get('conference', '')
            # filter by year
            if year in (2023, 2024, 2025):
                coauthors = pub_data['bib'].get('author', '')
                results.append({
                    'Title': title,
                    'Year': year,
                    'Journal/Conference': journal,
                    'Citations': citations,
                    'Co-authors': coauthors
                })
        return results
    return []

# Example outline for querying arXiv by author name
import arxiv
def get_arxiv_pubs(author_name):
    search = arxiv.Search(query=f'au:"{author_name}"', max_results=100)
    results = []
    for paper in arxiv.Client().results(search):
        year = paper.published.year
        if year in (2023, 2024, 2025):
            results.append({
                'Title': paper.title,
                'Year': year,
                'Journal/Conference': 'arXiv',
                'Citations': None,
                'Co-authors': ', '.join(paper.authors)
            })
    return results

# Combine Google Scholar and arXiv results (ResearchGate omitted or similar)
publications = []
publications += get_scholar_pubs("Firstname Lastname")
publications += get_arxiv_pubs("Firstname Lastname")

import pandas as pd
df = pd.DataFrame(publications)
df.to_excel("professor_publications.xlsx", index=False)




