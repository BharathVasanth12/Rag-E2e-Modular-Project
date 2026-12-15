import json
from pathlib import Path
from typing import List, Optional

from langchain_community.vectorstores import FAISS
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_core.retrievers import BaseRetriever
from langchain_ollama import OllamaEmbeddings
from langchain_openai import OpenAIEmbeddings

from src.config import Config


class VectorStore:
    """Create embeddings from Config, persist FAISS, and expose a retriever."""

    def __init__(self, config: Config, persist_dir: Optional[str | Path] = None) -> None:
        self.config = config
        self.embeddings = self._create_embeddings()
        self.persist_dir = Path(persist_dir) if persist_dir else None
        self.vectorstore = None
        self.retriever: Optional[BaseRetriever] = None

    def _create_embeddings(self) -> Embeddings:
        config = self.config
        if config.provider == "openai":
            if not config.api_key:
                raise ValueError(
                    "An OpenAI API key is required for embeddings. "
                    "Enter it in the sidebar or set OPENAI_API_KEY."
                )
            return OpenAIEmbeddings(model=config.embedding_model, api_key=config.api_key)
        if config.provider == "ollama":
            return OllamaEmbeddings(
                model=config.embedding_model,
                base_url=config.base_url,
                keep_alive=600,
            )
        raise ValueError(f"Provider {config.provider!r} is not supported for embeddings.")

    def create_retriever(self, documents: List[Document], k: int = 4) -> BaseRetriever:
        if not documents:
            raise ValueError("Documents are required to build a retriever.")
        self.vectorstore = FAISS.from_documents(documents, self.embeddings)
        self.retriever = self.vectorstore.as_retriever(search_kwargs={"k": k})
        if self.persist_dir is not None:
            self.save()
        return self.retriever

    def save(self, persist_dir: Optional[str | Path] = None) -> None:
        """Save the vector store to a directory.
        
        Args:
            persist_dir: The directory to save the vector store to.
            If not provided, the vector store will be saved to the directory specified in the config.
        """
        directory = Path(persist_dir or self.persist_dir or "")
        if not directory:
            raise ValueError("A persist directory is required to save the vector store.")
        if self.vectorstore is None:
            raise ValueError("Vectorstore not created. Ingest documents first.")
        directory.mkdir(parents=True, exist_ok=True)
        self.vectorstore.save_local(str(directory))
        self.persist_dir = directory

    def load(self, persist_dir: Optional[str | Path] = None, k: int = 4) -> BaseRetriever:
        """Load the vector store from a directory.
        
        Args:
            persist_dir: The directory to load the vector store from.
            If not provided, the vector store will be loaded from the directory specified in the config.
        """
        directory = Path(persist_dir or self.persist_dir or "")
        if not directory.exists():
            raise ValueError(f"Vector store not found at {directory}")
        self.vectorstore = FAISS.load_local(
            str(directory),
            self.embeddings,
            allow_dangerous_deserialization=True,
        )
        self.retriever = self.vectorstore.as_retriever(search_kwargs={"k": k})
        self.persist_dir = directory
        return self.retriever

    def save_metadata(self, metadata: dict) -> None:
        """Save metadata to a file.
        
        Args:
            metadata: The metadata to save.
            If not provided, the metadata will be saved to the directory specified in the config.
        """
        if self.persist_dir is None:
            return
        self.persist_dir.mkdir(parents=True, exist_ok=True)
        (self.persist_dir / "meta.json").write_text(
            json.dumps(metadata, indent=2),
            encoding="utf-8",
        )

    def load_metadata(self) -> dict:
        """Load metadata from a file.
        
        Args:
            If not provided, the metadata will be loaded from the directory specified in the config.
        """
        if self.persist_dir is None:
            return {}
        meta_path = self.persist_dir / "meta.json"
        if not meta_path.exists():
            return {}
        return json.loads(meta_path.read_text(encoding="utf-8"))

    def retrieve(self, query: str, k: int = 4) -> List[Document]:
        """Retrieve documents from the vector store.
        
        Args:
            query: The query to retrieve documents from.
            k: The number of documents to retrieve.
        """
        if self.retriever is None:
            raise ValueError("Retriever not created. Ingest documents first.")
        return self.retriever.invoke(query, k=k)