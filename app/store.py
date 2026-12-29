# from fileinput import filename

# from langchain_core.documents import Document
# from langchain_huggingface import HuggingFaceEmbeddings
# from langchain_chroma import Chroma

# # embeddings = HuggingFaceEmbeddings(
# #     model_name="sentence-transformers/all-MiniLM-L6-v2",
# #     encode_kwargs={"normalize_embeddings": True},
# # )
# embeddings = HuggingFaceEmbeddings(
#     model_name="sentence-transformers/all-MiniLM-L6-v2",
#     model_kwargs={"device": "cpu"},
#     encode_kwargs={"normalize_embeddings": True},
# )
# store = Chroma(
#     collection_name="chunks",
#     embedding_function=embeddings,
#     persist_directory="./chroma_db",
#     collection_metadata={"hnsw:space": "cosine"},#hsnw t buid the vecotr serach using this  and similariyty by cosine
# )


# # store=Chroma(collection_name="chunks",embedding_function=embeddings,persist_directory="./chroma_db",collection_metadata={"hnsw:space": "cosine"})
# def add_chunk(chunks, thread_id, file_name):
#     doc = [
#         Document(
#             page_content=c["text"],
#             metadata={"thread_id": thread_id, "filename": file_name, "page": c["page"]},
#         )
#         for c in chunks
#     ]
#     store.add_documents(doc)


# def search(thread_id, query, k=4):
#     result = store.similarity_search(query, filter={"thread_id": thread_id}, k=k)

#     return result


# def search_where(where, query, k=4):
#     return store.similarity_search(query, k=k, filter=where)


# def company_filter(allowed_visibility):
#     return {
#         "$and": [
#             {"scope": "company"},
#             {"visibility": {"$in": list(allowed_visibility)}},
#         ]
#     }
from langchain_core.documents import Document

# from langchain_huggingface import HuggingFaceEmbeddings
from pgvector import Vector
from psycopg.types.json import Jsonb
from fastembed import TextEmbedding
from app.db import pool


# embeddings = HuggingFaceEmbeddings(
#     model_name="sentence-transformers/all-MiniLM-L6-v2",
#     model_kwargs={"device": "cpu"},
#     encode_kwargs={"normalize_embeddings": True},
# )
class Embeddings:
    """Same MiniLM model as before, run by ONNX instead of PyTorch."""

    def __init__(self):
        self.model = TextEmbedding("sentence-transformers/all-MiniLM-L6-v2")

    def embed_documents(self, texts):
        return [v.tolist() for v in self.model.embed(texts)]

    def embed_query(self, text):
        return self.embed_documents([text])[0]


embeddings = Embeddings()


def _where(where):
    """Turn a filter like {"scope": "company"} into SQL plus its values."""
    if "$and" in where:
        parts, args = [], []
        for w in where["$and"]:
            clause, values = _where(w)
            parts.append(clause)
            args.extend(values)
        return " AND ".join(parts), args
    ((key, value),) = where.items()
    allowed = value["$in"] if isinstance(value, dict) else [value]
    return "metadata->>%s = ANY(%s)", [key, [str(v) for v in allowed]]


class PgStore:
    def add_documents(self, docs):
        vectors = embeddings.embed_documents([d.page_content for d in docs])
        rows = [
            (d.page_content, Jsonb(d.metadata), Vector(v).to_text())
            for d, v in zip(docs, vectors)
        ]
        # transaction: all chunks are saved, or none of them
        with pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO chunks (content, metadata, embedding) VALUES (%s, %s, %s::vector)",
                rows,
            )

    def similarity_search(self, query, k=4, filter=None):
        clause, args = _where(filter)
        vector = Vector(embeddings.embed_query(query)).to_text()
        with pool.connection() as conn:
            # <=> is cosine distance: the smallest distance is the closest meaning
            rows = conn.execute(
                f"SELECT content, metadata FROM chunks WHERE {clause} "
                "ORDER BY embedding <=> %s::vector LIMIT %s",
                [*args, vector, k],
            ).fetchall()
        return [
            Document(page_content=r["content"], metadata=r["metadata"]) for r in rows
        ]

    def get(self, where, include=None):
        clause, args = _where(where)
        with pool.connection() as conn:
            rows = conn.execute(
                f"SELECT content, metadata FROM chunks WHERE {clause} ORDER BY id", args
            ).fetchall()
        return {
            "documents": [r["content"] for r in rows],
            "metadatas": [r["metadata"] for r in rows],
        }

    def delete(self, where):
        clause, args = _where(where)
        with pool.connection() as conn:
            conn.execute(f"DELETE FROM chunks WHERE {clause}", args)


store = PgStore()


def add_chunk(chunks, thread_id, file_name):
    docs = [
        Document(
            page_content=c["text"],
            metadata={"thread_id": thread_id, "filename": file_name, "page": c["page"]},
        )
        for c in chunks
    ]
    store.add_documents(docs)


def search(thread_id, query, k=4):
    return store.similarity_search(query, filter={"thread_id": thread_id}, k=k)


def search_where(where, query, k=4):
    return store.similarity_search(query, k=k, filter=where)


def company_filter(allowed_visibility):
    return {
        "$and": [
            {"scope": "company"},
            {"visibility": {"$in": list(allowed_visibility)}},
        ]
    }
