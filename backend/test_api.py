import os
import sys
from dotenv import load_dotenv

load_dotenv()
sys.path.insert(0, os.getcwd())
from modules.brain import OpenAIBrain

try:
    brain = OpenAIBrain()
    print("Using model:", brain._effective_model)
    res = brain.chat([{'role': 'user', 'content': 'Namaste, kaise ho?'}])
    print("Response:", res)
except Exception as e:
    print("Error:", repr(e))
