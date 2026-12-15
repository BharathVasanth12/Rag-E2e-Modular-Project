import os
from pathlib import Path
from typing import List

os.environ.setdefault("USER_AGENT", "rag-e2e-project/0.1")

from langchain_community.document_loaders import (
    PyPDFDirectoryLoader,
    PyPDFLoader,
    TextLoader,
    WebBaseLoader,
)
from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

URL_TIMEOUT_SECONDS = 8

class DocumentProcessor:
    """Load files dropped into the data folder: .pdf, .md, .txt, and url.txt."""

    def __init__(self, chunk_size: int = 1000, chunk_overlap: int = 200) -> None:
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap
        self.text_splitter = RecursiveCharacterTextSplitter(
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
        )

    def load_from_url(self, url: str) -> List[Document]:
        loader = WebBaseLoader(
            web_paths=[url],
            requests_kwargs={"timeout": URL_TIMEOUT_SECONDS},
            header_template={"User-Agent": os.environ["USER_AGENT"]},
        )
        print(f"Loading from URL from function load_from_url: {url}")
        return loader.load()

    def load_from_pdf_dir(self, dir_path: str) -> List[Document]:
        loader = PyPDFDirectoryLoader(dir_path)
        return loader.load()

    def load_from_txt(self, file_path: str) -> List[Document]:
        loader = TextLoader(file_path, encoding="utf-8")
        return loader.load()

    def load_from_pdf(self, file_path: str) -> List[Document]:
        loader = PyPDFLoader(file_path)
        return loader.load()

    def split_documents(self, documents: object) -> List[Document]:
        if not isinstance(documents, list):
            raise ValueError("Documents must be a list")
        if not all(isinstance(doc, Document) for doc in documents):
            raise ValueError("Documents must be a list of documents")
        return self.text_splitter.split_documents(documents)

    def process_urls(self, urls: list[str]) -> List[Document]:
        documents: list[Document] = []
        for url in urls:
            documents.extend(self.load_from_url(url))
        return self.split_documents(documents)

    def load_data_directory(self, data_dir: str | Path) -> List[Document]:
        """Load .pdf/.md/.txt from the data folder, then append pages from url.txt."""
        folder = Path(data_dir)
        if not folder.exists() or not folder.is_dir():
            raise ValueError(f"Data folder not found: {folder}")

        documents: list[Document] = []
        for path in sorted(folder.iterdir()):
            if not path.is_file():
                continue
            if path.name.startswith("url.txt"):
                for line in path.read_text(encoding="utf-8").splitlines():
                    url = line.strip()
                    if url.startswith(("http://", "https://")):
                        documents.extend(self.load_from_url(url))
                continue
            suffix = path.suffix.lower()
            if suffix == ".pdf":
                documents.extend(self.load_from_pdf(str(path)))
            elif suffix in {".txt", ".md"}:
                documents.extend(self.load_from_txt(str(path)))

        if not documents:
            raise ValueError("No documents could be loaded from the data folder.")
        return self.split_documents(documents)
