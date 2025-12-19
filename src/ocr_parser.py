import re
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



def text_block(text, start, end):
    first = text.find(start) # position of the first occurrence
    second = text.find(end, first + len(start)) # position of the second occurrence

    if first != -1 and second != -1 and second > first:
        block = text[first + len(start):second]  # from first (exclusive) to second (exclusive)
    else:
        block = text  # fallback if there is no match
    return block


class InvoiceParser:
	def __init__(self,) -> None:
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


	def process_data(self, ocr_text: str = None, )-> None:
		if ocr_text is not None:
			self.ocr_text = ocr_text

		if not self.ocr_text:
			print("No OCR text to process.")
			return
		
		detect = matches_switch_format(self.ocr_text)
		if not detect.is_supported:
			print(f"Document format not supported: {detect.reason}")
			self.ocr_text = None
			return
        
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
		
		header_block = text_block(self.ocr_text, "Invoice", "Invoice")
		header_block = re.sub(r'\tPage\s+\d+\s+of\s+\d+\n', '', header_block) # remove "Page X of Y" lines

		match = re.search(r'([^\t\n]+)\t([^\n]+)', header_block, re.MULTILINE)

		if match:
			vendor_name = match.group(1).strip()
			vendor_city_state = match.group(2).strip()
		else:
			vendor_name = vendor_city_state = None

		po_match = re.search(r'(PO Box\s*\d+)[^\n]*', header_block)
		vendor_pobox = po_match.group(1).strip() if po_match else None

		vendor_address = None
		if vendor_pobox and vendor_city_state:
			vendor_address = f"{vendor_pobox}, {vendor_city_state}"

		self.vendor = {"name": vendor_name, "address": vendor_address}



	def parse_bill_to(self, ):
		if not self.ocr_text:
			self.bill_to = {"name": None, "address": None}
			return

		bill_block = text_block(self.ocr_text, "Invoice No.", "Account No.")

		bill_match = re.search(
			r'\n([^\n]+)\n([^\n]+)\n([^\n]+)\n', # three consecutive non-empty lines
			bill_block,
		)

		if bill_match:
			bill_to_name = bill_match.group(1).strip()
			addr_line1 = bill_match.group(2).strip()
			addr_line2 = bill_match.group(3).strip()
			bill_to_address = f"{addr_line1} {addr_line2}"
		else:
			bill_to_name = bill_to_address = None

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
			account_no = po_number = None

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

		items_block = text_block(self.ocr_text, "Description", "Please update your system")

		if not items_block:
			self.line_items = None
			return

		lines = items_block.splitlines()

		triple_num_re = re.compile(r'\d[\d,]*\.\d+.*\d[\d,]*\.\d+.*\d[\d,]*\.\d+')

		logical_items = []
		current_desc_lines = []
		current_nums_part = None # holds "qty\t rate\t amount" substring

		for line in lines:
			if not line.strip():
				continue

			if triple_num_re.search(line):
				# flush previous item, if any
				if current_desc_lines and current_nums_part:
					logical_items.append((" ".join(current_desc_lines), current_nums_part))

				# split new item line into description and numeric part
				m = re.search(r'(.+?)(\d[\d,]*\.\d+.*\d[\d,]*\.\d+.*\d[\d,]*\.\d+)', line)

				current_desc_lines = [m.group(1).strip()]
				current_nums_part = m.group(2).strip()
			else:
				if current_desc_lines: # continuation of previous description
					current_desc_lines.append(line.strip())

		# flush last item
		if current_desc_lines and current_nums_part:
			logical_items.append((" ".join(current_desc_lines), current_nums_part))

		items = []
		num_re = re.compile(r'-?\d[\d,]*\.\d+')

		for desc, num_part in logical_items:
			nums = num_re.findall(num_part)
			if len(nums) != 3:
				continue # skip weird lines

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

		self.line_items = items if items else None



	def parse_total(self, ):
		if not self.ocr_text:
			self.total = None
			return

		total_match = re.search(r'Total\s+USD\s*\$?([\d,]+\.\d+)',self.ocr_text,)
		self.total = float(total_match.group(1).replace(",", "")) if total_match else None
    

	def __str__(self,):
		print(self.invoice)
		return f""
	    
