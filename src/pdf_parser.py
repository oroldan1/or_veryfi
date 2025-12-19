from typing import Any, Dict, List, Optional
import os

from .ocr_parser import InvoiceParser as OCRInvoiceParser
from veryfi import Client

class InvoiceParser(OCRInvoiceParser):
	def __init__(self, client_id=None, client_secret=None, api_key=None, username="ogarcia") -> None:
		super().__init__()
		
		self.client_id = client_id or os.environ.get("client_id_veryfi")
		self.client_secret = client_secret or os.environ.get("client_secret_veryfi")
		self.api_key = api_key or os.environ.get("api_key_veryfi")
		self.username = username

		if not all([self.client_id, self.client_secret, self.username, self.api_key]):
			raise ValueError("one of the Veryfi credentials is missing in environment variables")

		self.__client = Client(self.client_id, self.client_secret, self.username, self.api_key)
		self.__default_categories = ['Grocery', 'Utilities', 'Travel']
		
	
	# ------------------------------------------------------------------
	# Public API: Veryfi call and high-level parsing
	# ------------------------------------------------------------------
	def pdf_to_ocr(self, file_path: str, categories: Optional[List[str]] = None):
		cat = categories if categories is not None else self.__default_categories
		response = self.__client.process_document(file_path, categories=cat)
		self.ocr_text = response.get("ocr_text", "") or "" # extract OCR text to ensure it's present
		

	def process_document(self, file_path: str = None, categories: Optional[List[str]] = None):
		self.pdf_to_ocr(file_path, categories)
		self.process_data()

