import sys

def add(a, b):
    return a + b

def subtract(a, b):
    return a - b

def multiply(a, b):
    return a * b

def divide(a, b):
    if b == 0:
        return "Error: Division by zero"
    return a / b

def main():
    if len(sys.argv) == 4:
        try:
            a = float(sys.argv[1])
            op = sys.argv[2]
            b = float(sys.argv[3])
            
            if op == '+':
                result = add(a, b)
            elif op == '-':
                result = subtract(a, b)
            elif op == '*':
                result = multiply(a, b)
            elif op == '/':
                result = divide(a, b)
            else:
                result = "Error: Invalid operator. Use +, -, *, /"
            
            print(result)
            
        except ValueError:
            print("Error: Invalid number format")
    else:
        print("Usage: python calculator.py <number1> <operator> <number2>")
        print("Example: python calculator.py 10 + 5")

if __name__ == "__main__":
    main()