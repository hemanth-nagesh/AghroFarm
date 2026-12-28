
import os
from dotenv import load_dotenv
from google import genai

# Load API key
load_dotenv()

API_KEY = os.getenv("GEMINI_API_KEY")

if not API_KEY:
    raise ValueError("GEMINI_API_KEY not found in .env")

# Initialize client
client = genai.Client(api_key=API_KEY)

# Gemma 4 model
MODEL = "gemma-4-31b-it"

print(f"Testing model: {MODEL}")
print("-" * 50)

try:
    response = client.models.generate_content(
        model=MODEL,
        contents="""
        You are an experienced Python backend engineer.

        Explain:
        1. How database connection pooling works.
        2. Why it is important for FastAPI applications.
        3. Show a simple Python implementation.
        """
    )

    print("\nGemma Response:\n")
    print(response.text)

    # Token usage, if available
    if response.usage_metadata:
        print("\nToken Usage:")
        print("Input tokens:",
              response.usage_metadata.prompt_token_count)
        print("Output tokens:",
              response.usage_metadata.candidates_token_count)

except Exception as e:
    print(f"\nAPI Error: {e}")
