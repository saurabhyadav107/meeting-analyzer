from fastapi import FastAPI
app = FastAPI()

@app.get("/")
def read_root():
    return ("This is a test api")

@app.post("/InsertItems")
def insertItems(ItemName:str, Price:float):
    result = {"ItemName":ItemName,
            "Price": Price}
    return result