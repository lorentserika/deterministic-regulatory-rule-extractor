
import tkinter as tk
from flask import Flask
import os

# Initialize Flask app
app = Flask(__name__)


class LoginWindow(tk.Toplevel):

    def __init__(self, master):
        key = os.environ.get("OPENAI_API_KEY", "")
        url = "https://api.openai.com/v1/chat/completions"
        super().__init__(master)
        self.result = None  # Initialize result to avoid AttributeError
        self.title("Login")
        self.geometry("300x180")
        self.resizable(False, False)

        tk.Label(self, text="OPENAI_API_KEY").pack(pady=(20, 2))
        self.username_var = tk.StringVar(master=self, value=key)
        self.username = tk.Entry(self, textvariable=self.username_var)
        self.username.pack()

        tk.Label(self, text="OPENAI_API_URL").pack(pady=(10, 2))
        self.password_var = tk.StringVar(master=self,value=url)
        self.password = tk.Entry(self, textvariable=self.password_var, show="*")

        self.password.pack()

        tk.Button(self, text="Login", command=self.login).pack(pady=15)

        self.bind("<Return>", lambda e: self.login())
        self.protocol("WM_DELETE_WINDOW", self.cancel)


    def login(self):
        print("Logged in as {} {}".format(self.username.get(), self.password.get()))
        os.environ["OPENAI_API_KEY"] = self.username.get()

        print("API key set for this session.")
        self.result = 1
        self.destroy()

    def cancel(self):
        self.result = None
        self.destroy()

def ask_login():
    """
    Avab login-akna ja TAGASTAB:
      (username, password)  või
      None (kui cancel)
    """
    root = tk.Tk()
    root.withdraw()  # peida põhiaken

    win = LoginWindow(root)
    root.wait_window(win)

    root.destroy()
    return win.result


