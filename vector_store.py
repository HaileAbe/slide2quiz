import chromadb

def get_chroma_collection():
    """Initializes or retrieves an in-memory ChromaDB collection."""
    client = chromadb.Client()
    return client.get_or_create_collection(name="lecture_slides")

def index_slides(collection, slides: list[dict], source_label: str = "Slide"):
    """Replace indexed source units with the supplied slides and sections."""
    existing = collection.get()
    if existing and existing.get("ids"):
        collection.delete(ids=existing["ids"])
        
    documents = [s["text"] for s in slides]
    metadatas = [
        {
            "slide_number": s["slide_number"],
            "source_label": s.get("source_label", source_label),
            "source_file": s.get("source_file", ""),
        }
        for s in slides
    ]
    ids = [f"{source_label.lower()}_{index}" for index in range(len(slides))]
    
    if documents:
        collection.add(documents=documents, metadatas=metadatas, ids=ids)

def search_slides(
    collection,
    query: str,
    total_slides: int,
    num_questions: int = 3,
    source_label: str = "Slide",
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
            source_file = meta.get("source_file", "")
            source_unit = (
                f"--- {meta.get('source_label', source_label)} "
                f"{meta['slide_number']}"
            )
            if source_file:
                source_unit += f" | source_file: {source_file}"
            context += (
                f"{source_unit} ---\n{doc}\n\n"
            )
    return context
