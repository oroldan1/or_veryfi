from typing import Any, Dict, List, Optional
import os, re
import pandas as pd
from veryfi import Client

from dataclasses import dataclass

@dataclass
class DetectResult:
    is_supported: bool
    reason: str

def matches_switch_format(ocr_text: str) -> DetectResult:
    text = ocr_text

    # 1) Key vendor markers – very specific to this template
    has_switch = "switch" in text.lower()
	
    has_po_box = "PO Box 674592" in text or "PO Box 674592" in text.replace(" ", "")
    # 2) Header labels
    has_header_labels = (
        "Invoice Date" in text and
        "Due Date" in text and
        ("Invoice No." in text or "Invoice No" in text)
    )
    # 3) Table headings for line items
    has_table = (
        "Description" in text and
        "Quantity" in text and
        "Rate" in text and
        "Amount" in text
    )
    # 4) Footer marker
    has_footer = "Please update your system" in text

    # 5) Reuse vendor line logic to confirm vendor line presence
    first = text.find("Invoice")
    second = text.find("Invoice", first + len("Invoice"))
    if first != -1 and second != -1 and second > first:
        header = text[first:second]
    else:
        header = text

    header = re.sub(r'\tPage\s+\d+\s+of\s+\d+\n', '', header)

    match = re.search(r'Invoice\s*\n([^\t\n]+)\t([^\n]+)', header)
    vendor_line_ok = bool(match)

    score = sum([
        has_switch,
        has_po_box,
        has_header_labels,
        has_table,
        has_footer,
        vendor_line_ok,
    ])

    if score >= 4 and vendor_line_ok and has_header_labels:
        return DetectResult(True, f"score={score}")
    return DetectResult(False, f"score={score}")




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
		self.line_items = None
		self.total = None
		

	def set_invoice(self, )-> None:
		self.invoice = {
            "vendor": self.vendor,
            "bill_to": self.bill_to,
            "general_fields": self.general_fields,
            "line_items": self.line_items,
            "total": self.total,
        }


	def process_document(self, file_path: str, categories: Optional[List[str]] = None):
		cat = categories if categories is not None else self.__default_categories
		response = self.__client.process_document(file_path, categories=cat)
		self.ocr_text = response.get("ocr_text", "") or "" # extract OCR text to ensure it's present
		
		detect = matches_switch_format(self.ocr_text)
		if not detect.is_supported:
			print(f"Document format not supported: {detect.reason}")
			self.ocr_text = None
			return
			# raise ValueError(f"Document format not supported: {detect.reason}")
        
		self.parse_vendor()
		self.parse_bill_to()
		self.parse_general_fields()
		self.parse_line_items()
		self.parse_total()
		self.set_invoice()

	# ------------------------------------------------------------------
	# Parsing helpers operating only on OCR text
	# ------------------------------------------------------------------
	def parse_vendor(self, ):
		if not self.ocr_text:
			self.vendor = {"name": None, "address": None}
			return

		first = self.ocr_text.find("Invoice")
		second = self.ocr_text.find("Invoice", first + len("Invoice"))

		if first != -1 and second != -1 and second > first:
			header = self.ocr_text[first:second]
		else:
			header = self.ocr_text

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



	def parse_bill_to(self, ):
		if not self.ocr_text:
			self.bill_to = {"name": None, "address": None}
			return

		start = self.ocr_text.find("Invoice No.")
		end = self.ocr_text.find("Account No.")

		if start != -1 and end != -1 and end > start:
			bill_block = self.ocr_text[start:end]
		else:
			bill_block = self.ocr_text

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


	def parse_general_fields(self, ):
		if not self.ocr_text:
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
			self.ocr_text,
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
			self.ocr_text,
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



	def parse_line_items(self, ):
		if not self.ocr_text:
			self.line_items = None
			return

		start = self.ocr_text.find("Description")
		end = self.ocr_text.find("Please update your system")

		if start != -1 and end != -1 and end > start:
			items_block = self.ocr_text[start:end]
		else:
			items_block = ""

		if not items_block:
			self.line_items = None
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
			self.line_items = None
			return

		self.line_items = items



	def parse_total(self, ):
		if not self.ocr_text:
			self.total = None
			return

		total_match = re.search(r'Total\s+USD\s*\$?([\d,]+\.\d+)',self.ocr_text,)

		if not total_match:
			self.total = None
			return

		self.total = float(total_match.group(1).replace(",", "")) if total_match else None
    

	def __str__(self,):
		# return f"Vendor: {self.vendor}\nBill To: {self.bill_to}\nInvoice: {self.general_fields}\nTotal: {self.total}"
		print(self.invoice)
		return f""
	    
