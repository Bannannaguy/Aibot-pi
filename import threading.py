import threading
import tkinter as tk
from tkinter.scrolledtext import ScrolledText

import ollama

MODEL = "gemma3:4b"

def send_message(event=None):
    text = entry.get().strip()
    if not text:
        return

    entry.delete(0, tk.END)
    chat.insert(tk.END, f"You: {text}\n")
    chat.see(tk.END)
    send_button.config(state=tk.DISABLED)

    threading.Thread(target=get_reply, args=(text,), daemon=True).start()

def get_reply(text):
    try:
        response = ollama.chat(
            model=MODEL,
            messages=[{"role": "user", "content": text}]
        )
        reply = response["message"]["content"]
    except Exception as e:
        reply = f"Couldn't reach Ollama: {e}"

    # Tkinter UI updates should happen on the main thread.
    root.after(0, show_reply, reply)

def show_reply(reply):
    chat.insert(tk.END, f"Bot: {reply}\n\n")
    chat.see(tk.END)
    send_button.config(state=tk.NORMAL)

root = tk.Tk()
root.title("Ollama Chatbot")
root.geometry("600x450")

chat = ScrolledText(root, wrap=tk.WORD, state=tk.NORMAL)
chat.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

entry = tk.Entry(root)
entry.pack(fill=tk.X, padx=10, pady=(0, 8))
entry.bind("<Return>", send_message)

send_button = tk.Button(root, text="Send", command=send_message)
send_button.pack(pady=(0, 10))

root.mainloop()
