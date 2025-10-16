import os
from openai import OpenAI
from PyPDF2 import PdfReader, PdfWriter
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import letter
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.utils import ImageReader
from PIL import Image
import io
import json
from dotenv import load_dotenv
import base64

# Load environment variables
load_dotenv()

class PDFFormFiller:
    def __init__(self, api_key=None):
        """Initialize the PDF Form Filler with OpenAI API"""
        self.client = OpenAI(api_key=api_key or os.getenv('OPENAI_API_KEY'))
        
    def extract_form_fields(self, pdf_path):
        """Extract form fields from PDF"""
        reader = PdfReader(pdf_path)
        fields = {}
        
        if reader.get_fields():
            for field_name, field_data in reader.get_fields().items():
                fields[field_name] = {
                    'type': field_data.get('/FT', 'Unknown'),
                    'value': field_data.get('/V', ''),
                    'default': field_data.get('/DV', '')
                }
        
        return fields
    
    def is_flat_pdf(self, pdf_path):
        """Check if PDF has fillable fields or is flat"""
        reader = PdfReader(pdf_path)
        fields = reader.get_fields()
        return fields is None or len(fields) == 0
    
    def analyze_with_vision(self, file_path):
        """Use OpenAI Vision to analyze PDF/Image and identify field positions"""
        # Convert to image if PDF
        if file_path.lower().endswith('.pdf'):
            from pdf2image import convert_from_path
            images = convert_from_path(file_path, first_page=1, last_page=1)
            image = images[0]
        else:
            image = Image.open(file_path)
        
        # Convert image to base64
        buffered = io.BytesIO()
        image.save(buffered, format="PNG")
        img_str = base64.b64encode(buffered.getvalue()).decode()
        
        prompt = """Analyze this form image and identify all fillable fields with their approximate positions.
        
        For each field, provide:
        1. Field label/name
        2. Field type (text, number, date, checkbox, etc.)
        3. Approximate X coordinate (0-100 scale, left to right)
        4. Approximate Y coordinate (0-100 scale, top to bottom)
        5. Field width estimate (in percentage)
        
        Return as JSON:
        {
            "page_width": estimated_width_in_points,
            "page_height": estimated_height_in_points,
            "fields": [
                {
                    "label": "field_name",
                    "type": "text|checkbox|date|number",
                    "x_percent": 10,
                    "y_percent": 20,
                    "width_percent": 30
                }
            ]
        }
        """
        
        response = self.client.chat.completions.create(
            model="gpt-4o",
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:image/png;base64,{img_str}"
                            }
                        }
                    ]
                }
            ],
            response_format={"type": "json_object"}
        )
        
        return json.loads(response.choices[0].message.content)
    
    def fill_pdf_form(self, input_pdf, output_pdf, field_data):
        """Fill PDF form with provided data (for forms with fillable fields)"""
        reader = PdfReader(input_pdf)
        writer = PdfWriter()
        
        # Copy pages and fill fields
        for page in reader.pages:
            writer.add_page(page)
        
        # Update form fields
        if reader.get_fields():
            for field_name, value in field_data.items():
                try:
                    writer.update_page_form_field_values(
                        writer.pages[0], {field_name: value}
                    )
                except Exception as e:
                    print(f"Warning: Could not fill field '{field_name}': {e}")
        
        # Write to output file
        with open(output_pdf, 'wb') as output_file:
            writer.write(output_file)
    
    def fill_flat_pdf(self, input_pdf, output_pdf, field_data, field_positions=None):
        """Fill flat PDF using overlay method"""
        reader = PdfReader(input_pdf)
        writer = PdfWriter()
        
        # Get page dimensions
        first_page = reader.pages[0]
        page_width = float(first_page.mediabox.width)
        page_height = float(first_page.mediabox.height)
        
        # If no field positions provided, use AI to detect them
        if field_positions is None:
            print("Analyzing form layout with AI Vision...")
            analysis = self.analyze_with_vision(input_pdf)
            field_positions = self._convert_positions(analysis, page_width, page_height, field_data)
        
        for page_num, page in enumerate(reader.pages):
            # Create overlay
            packet = io.BytesIO()
            can = canvas.Canvas(packet, pagesize=(page_width, page_height))
            
            # Set font
            can.setFont("Helvetica", 10)
            
            # Add text at specified positions
            for field_info in field_positions:
                if field_info.get('page', 0) == page_num:
                    x = field_info.get('x', 100)
                    y = field_info.get('y', 700)
                    value = str(field_info.get('value', ''))
                    
                    # Handle checkboxes
                    if field_info.get('type') == 'checkbox':
                        if value.lower() in ['yes', 'true', '1', 'x']:
                            can.drawString(x, y, 'X')
                    else:
                        can.drawString(x, y, value)
            
            can.save()
            packet.seek(0)
            
            # Merge overlay with original page
            overlay_pdf = PdfReader(packet)
            page.merge_page(overlay_pdf.pages[0])
            writer.add_page(page)
        
        with open(output_pdf, 'wb') as output_file:
            writer.write(output_file)
    
    def fill_image(self, input_image, output_image, field_data, field_positions=None):
        """Fill an image form and save as image"""
        from PIL import Image, ImageDraw, ImageFont
        
        # Open image
        img = Image.open(input_image)
        draw = ImageDraw.Draw(img)
        
        # Try to use a better font
        try:
            font = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 20)
        except:
            font = ImageFont.load_default()
        
        # If no field positions provided, use AI to detect them
        if field_positions is None:
            print("Analyzing form layout with AI Vision...")
            analysis = self.analyze_with_vision(input_image)
            field_positions = self._convert_positions(analysis, img.width, img.height, field_data)
        
        # Draw text on image
        for field_info in field_positions:
            x = field_info.get('x', 100)
            y = field_info.get('y', 100)
            value = str(field_info.get('value', ''))
            
            if field_info.get('type') == 'checkbox':
                if value.lower() in ['yes', 'true', '1', 'x']:
                    draw.text((x, y), 'X', fill='black', font=font)
            else:
                draw.text((x, y), value, fill='black', font=font)
        
        # Save filled image
        img.save(output_image)
        print(f"Filled image saved to: {output_image}")
    
    def convert_image_to_pdf(self, image_path, pdf_path):
        """Convert filled image to PDF"""
        img = Image.open(image_path)
        img_width, img_height = img.size
        
        # Create PDF
        packet = io.BytesIO()
        can = canvas.Canvas(packet, pagesize=(img_width, img_height))
        can.drawImage(ImageReader(img), 0, 0, width=img_width, height=img_height)
        can.save()
        
        # Save PDF
        with open(pdf_path, 'wb') as f:
            f.write(packet.getvalue())
    
    def _convert_positions(self, analysis, page_width, page_height, field_data):
        """Convert percentage positions from AI to absolute coordinates"""
        positions = []
        fields_info = analysis.get('fields', [])
        
        for field_info in fields_info:
            label = field_info.get('label', '')
            
            # Try to match field label with data keys
            matched_key = None
            for key in field_data.keys():
                if key.lower() in label.lower() or label.lower() in key.lower():
                    matched_key = key
                    break
            
            if matched_key:
                x_percent = field_info.get('x_percent', 10)
                y_percent = field_info.get('y_percent', 50)
                
                # Convert percentage to absolute coordinates
                x = (x_percent / 100) * page_width
                # Y is measured from bottom in PDF, so invert
                y = page_height - ((y_percent / 100) * page_height)
                
                positions.append({
                    'x': x,
                    'y': y,
                    'value': field_data[matched_key],
                    'type': field_info.get('type', 'text'),
                    'page': 0
                })
        
        return positions
    
    def fill_form_with_json(self, input_file, json_path, output_path=None):
        """Fill form (PDF or Image) directly with data from JSON file"""
        
        # Determine file type
        file_ext = os.path.splitext(input_file)[1].lower()
        
        if not output_path:
            base_name = os.path.splitext(input_file)[0]
            if file_ext in ['.jpg', '.jpeg', '.png']:
                output_path = f"{base_name}_filled{file_ext}"
            else:
                output_path = f"{base_name}_filled.pdf"
        
        # Load JSON data
        print(f"Loading data from: {json_path}")
        with open(json_path, 'r') as f:
            form_data = json.load(f)
        
        print(f"Loaded {len(form_data)} fields from JSON")
        
        # Handle different file types
        if file_ext == '.pdf':
            print(f"Processing PDF: {input_file}")
            
            # Check if PDF has fillable fields or is flat
            if self.is_flat_pdf(input_file):
                print("Detected flat PDF - using overlay method with AI positioning")
                self.fill_flat_pdf(input_file, output_path, form_data)
            else:
                print("Detected fillable PDF - using standard form filling")
                try:
                    self.fill_pdf_form(input_file, output_path, form_data)
                except Exception as e:
                    print(f"Standard fill failed: {e}")
                    print("Falling back to overlay method...")
                    self.fill_flat_pdf(input_file, output_path, form_data)
        
        elif file_ext in ['.jpg', '.jpeg', '.png', '.bmp', '.tiff']:
            print(f"Processing image: {input_file}")
            self.fill_image(input_file, output_path, form_data)
            
            # Optionally convert to PDF
            if output_path.endswith('.pdf'):
                temp_img = output_path.replace('.pdf', '_temp.png')
                self.fill_image(input_file, temp_img, form_data)
                self.convert_image_to_pdf(temp_img, output_path)
                os.remove(temp_img)
        
        else:
            print(f"Unsupported file type: {file_ext}")
            return None
        
        print(f"\n✓ Success! Filled form saved to: {output_path}")
        return output_path


# Example usage
if __name__ == "__main__":
    import sys
    
    # --- Define Input/Output and Hardcoded Data ---
    PDF_INPUT_FILE = "pdfcrowd.pdf"
    PDF_OUTPUT_FILE = "pdfcrowd_filled_test.pdf"
    MANUAL_FORM_DATA = {
        "Favorite Color": "blue",
        "Location": "mumbai"
    }
    # ---------------------------------------------
    
    # Initialize the form filler
    filler = PDFFormFiller()
    
    # Check command line arguments
    if len(sys.argv) >= 3:
        # Command line mode: python pdf_form_filler.py input.pdf data.json [output.pdf]
        input_file = sys.argv[1]
        json_file = sys.argv[2]
        output_file = sys.argv[3] if len(sys.argv) > 3 else None
        
        if not os.path.exists(input_file):
            print(f"Error: File not found: {input_file}")
            sys.exit(1)
        
        if not os.path.exists(json_file):
            print(f"Error: JSON file not found: {json_file}")
            sys.exit(1)
        
        result = filler.fill_form_with_json(input_file, json_file, output_file)
        if result:
            print(f"\nFilled form created: {result}")
    else:
        # Manual Test Mode (Use your hardcoded data)
        print("--- Running Manual Test Mode ---")
        
        if not os.path.exists(PDF_INPUT_FILE):
            print(f"Error: PDF file not found: {PDF_INPUT_FILE}")
            print("Please rename your file or update the PDF_INPUT_FILE variable.")
            sys.exit(1)

        print(f"Step 1: Using hardcoded data for {PDF_INPUT_FILE}...")
        print(f"Step 2: Attempting to fill fields: {MANUAL_FORM_DATA}")
        
        # First, check if it's a flat PDF or has fillable fields
        file_ext = os.path.splitext(PDF_INPUT_FILE)[1].lower()
        
        if file_ext == '.pdf':
            if filler.is_flat_pdf(PDF_INPUT_FILE):
                print("Detected flat PDF - using overlay method with AI positioning")
                try:
                    filler.fill_flat_pdf(PDF_INPUT_FILE, PDF_OUTPUT_FILE, MANUAL_FORM_DATA)
                    print(f"\n✓ Success! Filled form saved to: {PDF_OUTPUT_FILE}")
                except Exception as e:
                    print(f"Error during filling process: {e}")
            else:
                print("Detected fillable PDF - using standard form filling")
                try:
                    filler.fill_pdf_form(PDF_INPUT_FILE, PDF_OUTPUT_FILE, MANUAL_FORM_DATA)
                    print(f"\n✓ Success! Filled form saved to: {PDF_OUTPUT_FILE}")
                    print("Note: If fields don't appear filled, verify the exact field names using a PDF editor.")
                except Exception as e:
                    print(f"Error during standard filling: {e}")
                    print("Falling back to overlay method...")
                    try:
                        filler.fill_flat_pdf(PDF_INPUT_FILE, PDF_OUTPUT_FILE, MANUAL_FORM_DATA)
                        print(f"\n✓ Success! Filled form saved to: {PDF_OUTPUT_FILE}")
                    except Exception as e2:
                        print(f"Error with overlay method: {e2}")
                        print("Action needed: Verify field names or try with JSON file mode.")
        
        print("\n--- Alternative Usage ---")
        print("To use with external JSON file:")
        print(f"  python {sys.argv[0]} <input_file> <json_data> [output_file]")
        print("\nSupported input formats:")
        print("  - PDF (fillable or flat)")
        print("  - Images (JPG, PNG, BMP, TIFF)")
        print("\nJSON file format example:")
        print(json.dumps({
            "Name": "John Doe",
            "Email": "john.doe@example.com",
            "Phone": "(555) 123-4567",
            "Address": "123 Main Street",
            "City": "San Francisco",
            "State": "CA",
            "Zip": "94102"
        }, indent=2))