from dotenv import load_dotenv
from google import genai
import os
# Load API key
load_dotenv()

API_KEY = os.getenv("GEMINI_API_KEY")

if not API_KEY:
    raise ValueError("GEMINI_API_KEY not found in .env")

# Initialize client
client = genai.Client(api_key=API_KEY)

response = client.models.generate_content(
    model="gemma-4-31b-it",
    contents="how can we start farming",
    config={
        'system_instruction': "You are a helpful assistant.",
    }
)

print(response.text)