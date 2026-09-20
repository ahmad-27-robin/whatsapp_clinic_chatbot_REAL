"""
Chat with your agent in the terminal — no WhatsApp account needed.

Run:  python cli_test.py

Type your messages like a customer would. Type 'IMG' as a message to simulate
sending an image (used to simulate the payment receipt step).
Type 'exit' to quit.
"""
import config
import bot.core as core

PHONE = "test-user"

print("Clinic bot CLI — type 'exit' to quit, type 'IMG' to simulate sending an image.\n")
print("(Running with the LLM agent)\n")

while True:
    msg = input("You: ")
    if msg.strip().lower() == "exit":
        break
    has_image = msg.strip().upper() == "IMG"
    text = "" if has_image else msg
    reply = core.handle_message(PHONE, text, has_image=has_image)
    print(f"Bot: {reply}\n")
