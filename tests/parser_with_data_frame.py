from typing import Any, Dict, List, Optional
import os, re
import pandas as pd
from veryfi import Client


class InvoiceParser:
	def __init__(self,) -> None:
		self.client_id = os.environ.get("client_id_veryfi")
		self.client_secret = os.environ.get("client_secret_veryfi")
		self.api_key = os.environ.get("api_key_veryfi")
		self.username = "ogarcia"

		if not all([self.client_id, self.client_secret, self.username, self.api_key]):
			raise ValueError("one of the Veryfi credentials is missing in environment variables")

		self.__client = Client(self.client_id, self.client_secret, self.username, self.api_key)
		self.__default_categories = ['Grocery', 'Utilities', 'Travel']
		self.__default_line_items = pd.DataFrame(columns=["description", "quantity", "rate", "amount"])
		
		self.reset()

	# ------------------------------------------------------------------
	# Public API: Veryfi call and high-level parsing
	# ------------------------------------------------------------------
	def reset(self, )-> None:
		self.vendor = {"name": None, "address": None}
		self.bill_to = {"name": None, "address": None}
		self.general_fields = {
            "invoice_date": None,
            "due_date": None,
            "invoice_no": None,
            "account_no": None,
            "po_number": None,
        }
		self.line_items = self.__default_line_items
		self.total = None


	def process_document(self, file_path: str, categories: Optional[List[str]] = None) -> Dict[str, Any]:
		cat = categories if categories is not None else self.__default_categories
		response = self.__client.process_document(file_path, categories=cat)
		text = response.get("ocr_text", "") or "" # extract OCR text to ensure it's present
		
		self.parse_vendor(text)
		self.parse_bill_to(text)
		self.parse_general_fields(text)
		self.parse_line_items(text)
		self.parse_total(text)

	# ------------------------------------------------------------------
	# Parsing helpers operating only on OCR text
	# ------------------------------------------------------------------
	def parse_vendor(self, text: str):
		if not text:
			self.vendor = {"name": None, "address": None}
			return

		first = text.find("Invoice")
		second = text.find("Invoice", first + len("Invoice"))

		if first != -1 and second != -1 and second > first:
			header = text[first:second]
		else:
			header = text

		header = re.sub(r'\tPage\s+\d+\s+of\s+\d+\n', '', header)

		match = re.search(r'Invoice\s*\n([^\t\n]+)\t([^\n]+)', header)
		if match:
			vendor_name = match.group(1).strip()
			vendor_city_state = match.group(2).strip()
		else:
			vendor_name = None
			vendor_city_state = None

		po_match = re.search(r'(PO Box\s*\d+)[^\n]*', header)
		vendor_pobox = po_match.group(1).strip() if po_match else None

		vendor_address = None
		if vendor_pobox and vendor_city_state:
			vendor_address = f"{vendor_pobox}, {vendor_city_state}"

		self.vendor = {"name": vendor_name, "address": vendor_address}



	def parse_bill_to(self, text: str):
		if not text:
			self.bill_to = {"name": None, "address": None}
			return

		start = text.find("Invoice No.")
		end = text.find("Account No.")

		if start != -1 and end != -1 and end > start:
			bill_block = text[start:end]
		else:
			bill_block = text

		bill_match = re.search(
			r'\n([^\n]+)\n([^\n]+)\n([^\n]+)\n',
			bill_block,
		)

		if bill_match:
			bill_to_name = bill_match.group(1).strip()
			addr_line1 = bill_match.group(2).strip()
			addr_line2 = bill_match.group(3).strip()
			bill_to_address = f"{addr_line1} {addr_line2}"
		else:
			bill_to_name = None
			bill_to_address = None

		self.bill_to = {"name": bill_to_name, "address": bill_to_address}


	def parse_general_fields(self, text: str) -> Dict[str, Optional[str]]:
		if not text:
			self.general_fields = {
				"invoice_date": None,
				"due_date": None,
				"invoice_no": None,
				"account_no": None,
				"po_number": None,
			}
			return

		inv_match = re.search(
			r'Invoice Date\s+Due Date\s+Invoice No\.\s*\n\s*'
            r'(\d{2}/\d{2}/\d{2})\s+(\d{2}/\d{2}/\d{2})\s+(\d+)',
			text,
		)

		if inv_match:
			invoice_date = inv_match.group(1)
			due_date = inv_match.group(2)
			invoice_no = inv_match.group(3)
		else:
			invoice_date = None
			due_date = None
			invoice_no = None

		acc_po_match = re.search(
			r'Account No\.[^\n]*\n[^\n]*\n([A-Z0-9\-]+)\s+([A-Z0-9\-]+)',
			text,
		)

		if acc_po_match:
			account_no = acc_po_match.group(1).strip()
			po_number = acc_po_match.group(2).strip()
		else:
			account_no = None
			po_number = None

		self.general_fields = {
			"invoice_date": invoice_date,
			"due_date": due_date,
			"invoice_no": invoice_no,
			"account_no": account_no,
			"po_number": po_number,
		}



	def parse_line_items(self, text: str):
		if not text:
			self.line_items = self.__default_line_items
			return

		start = text.find("Description")
		end = text.find("Please update your system")

		if start != -1 and end != -1 and end > start:
			items_block = text[start:end]
		else:
			items_block = ""

		if not items_block:
			self.line_items = self.__default_line_items
			return


		items_block = "\n".join(items_block.splitlines()[1:]) ## drop header row with "Description   Quantity   Rate   Amount"

		lines = items_block.splitlines()
		# if len(lines) > 1:
		# 	lines = lines[1:]
		# else:
		# 	lines = []

		triple_num_re = re.compile(r'\d[\d,]*\.\d+.*\d[\d,]*\.\d+.*\d[\d,]*\.\d+')

		logical_items = []
		current_desc_lines = []
		current_nums_part = None

		for line in lines:
			if not line.strip():
				continue

			if triple_num_re.search(line):
				if current_desc_lines and current_nums_part:
					logical_items.append((" ".join(current_desc_lines), current_nums_part))

				m = re.search(r'(.+?)(\d[\d,]*\.\d+.*\d[\d,]*\.\d+.*\d[\d,]*\.\d+)', line)

				# if not m:
				# 	current_desc_lines = []
				# 	current_nums_part = None
				# 	continue

				current_desc_lines = [m.group(1).strip()]
				current_nums_part = m.group(2).strip()
			else:
				if current_desc_lines:
					current_desc_lines.append(line.strip())

		if current_desc_lines and current_nums_part:
			logical_items.append((" ".join(current_desc_lines), current_nums_part))

		items = []
		num_re = re.compile(r'-?\d[\d,]*\.\d+')

		for desc, num_part in logical_items:
			nums = num_re.findall(num_part)
			if len(nums) != 3:
				continue

			qty = float(nums[0].replace(",", ""))
			rate = float(nums[1].replace(",", ""))
			amt = float(nums[2].replace(",", ""))
			tax_rate = ""  # not provided in this example
			sku = ""       # not provided in this example
			

			items.append(
				{
					"sku": sku,
					"description": desc,
					"quantity": qty,
					"tax_rate": tax_rate,
					"price": rate,
					"total": amt,
				}
			)

		if not items:
			self.line_items = self.__default_line_items
			return

		self.line_items = pd.DataFrame(items)



	def parse_total(self, text: str):
		if not text:
			self.total = None
			return

		total_match = re.search(r'Total\s+USD\s*\$?([\d,]+\.\d+)',text,)

		if not total_match:
			self.total = None
			return

		self.total = float(total_match.group(1).replace(",", "")) if total_match else None
    

	def __str__(self,):
		return f"Vendor: {self.vendor}\nBill To: {self.bill_to}\nInvoice: {self.general_fields}\nTotal: {self.total}"
		# return f"Vendor: {self.vendor}\nBill To: {self.bill_to}\nInvoice: {self.invoice}\nLine Items:\n{self.line_items}\nTotal: {self.total}"
	    
