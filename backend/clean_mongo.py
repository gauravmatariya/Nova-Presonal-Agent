from pymongo import MongoClient
client = MongoClient("mongodb://localhost:27017/")
col = client["novaDB"]["memory"]

# Delete "user_name" since "name" exists
col.delete_one({"key": "user_name"})

# Let's ensure only the standard keys exist
# name, birth_date, city, language, etc.
# Check what's left
for doc in col.find({}, {"_id": 0}):
    print(doc.get("key", ""), "->", str(doc.get("value", "")).encode('utf-8', 'replace').decode('utf-8'))
