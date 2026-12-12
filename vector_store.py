import chromadb

def get_chroma_collection():
    """Initializes or retrieves an in-memory ChromaDB collection."""
    client = chromadb.Client()
    return client.get_or_create_collection(name="lecture_slides")

def index_slides(collection, slides: list[dict]):
    """Clears previous embeddings and indexes current slide texts into ChromaDB."""
    existing = collection.get()
    if existing and existing.get("ids"):
        collection.delete(ids=existing["ids"])
        
    documents = [s["text"] for s in slides]
    metadatas = [{"slide_number": s["slide_number"]} for s in slides]
    ids = [f"slide_{s['slide_number']}" for s in slides]
    
    if documents:
        collection.add(documents=documents, metadatas=metadatas, ids=ids)

def search_slides(
    collection,
    query: str,
    total_slides: int,
    num_questions: int = 3,
) -> str:
    """Retrieve relevant slides, scaling context with requested quiz size."""
    search_term = query.strip() if query.strip() else "key concepts summary exam"
    n_results = min(max(3, num_questions), total_slides) if total_slides > 0 else 1
    
    results = collection.query(query_texts=[search_term], n_results=n_results)
    
    context = ""
    documents = results.get("documents") or []
    metadatas = results.get("metadatas") or []
    if documents and metadatas:
        for doc, meta in zip(documents[0], metadatas[0]):
            context += f"--- Slide {meta['slide_number']} ---\n{doc}\n\n"
    return context
