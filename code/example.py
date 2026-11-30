from dotenv import load_dotenv
import os

load_dotenv()
model = os.getenv("ANTHROPIC_MODEL")
print(model)

