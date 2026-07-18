import json
from pymongo import MongoClient
client = MongoClient("mongodb://localhost:27017/")
col = client["novaDB"]["memory"]
for doc in col.find({}, {"_id": 0}):
    print(json.dumps(doc, default=str))
