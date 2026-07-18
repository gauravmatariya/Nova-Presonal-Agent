import json
from pymongo import MongoClient
client = MongoClient("mongodb://localhost:27017/")
col = client["novaDB"]["memory"]
for doc in col.find({}, {"_id": 0}):
    print(doc.get("key", ""), "->", str(doc.get("value", "")).encode('utf-8', 'replace').decode('utf-8'))
