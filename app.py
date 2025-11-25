import customtkinter as ctk
from googletrans import Translator

# Initialize the Translator
translator = Translator()

# Create the main window
app = ctk.CTk()
app.title("AI Translator — CustomTkinter")
app.geometry("500x400")

# Define available languages
languages = {
    'en': 'English', 'ta': 'Tamil', 'hi': 'Hindi', 'fr': 'French',
    'es': 'Spanish', 'de': 'German', 'zh-cn': 'Chinese', 'ja': 'Japanese',
    'ru': 'Russian', 'ko': 'Korean', 'it': 'Italian', 'ar': 'Arabic',
    'pt': 'Portuguese', 'el': 'Greek', 'tr': 'Turkish'
}

# --- Title ---
title_label = ctk.CTkLabel(app, text="🌐 AI Translator", font=("Arial", 22, "bold"))
title_label.pack(pady=10)

# --- Input Text Box ---
input_label = ctk.CTkLabel(app, text="Enter Text:", font=("Arial", 14))
input_label.pack()
input_box = ctk.CTkTextbox(app, width=400, height=80)
input_box.pack(pady=5)

# --- Language Selection ---
frame = ctk.CTkFrame(app)
frame.pack(pady=10)

src_lang_var = ctk.StringVar(value="en")
dest_lang_var = ctk.StringVar(value="ta")

src_menu = ctk.CTkOptionMenu(frame, variable=src_lang_var, values=list(languages.keys()))
src_menu.grid(row=0, column=0, padx=10)
to_label = ctk.CTkLabel(frame, text="→")
to_label.grid(row=0, column=1)
dest_menu = ctk.CTkOptionMenu(frame, variable=dest_lang_var, values=list(languages.keys()))
dest_menu.grid(row=0, column=2, padx=10)

# --- Output Text Box ---
output_label = ctk.CTkLabel(app, text="Translated Text:", font=("Arial", 14))
output_label.pack()
output_box = ctk.CTkTextbox(app, width=400, height=80)
output_box.pack(pady=5)

# --- Translate Button ---
def translate_text():
    text = input_box.get("1.0", "end").strip()
    src = src_lang_var.get()
    dest = dest_lang_var.get()
    if not text:
        output_box.delete("1.0", "end")
        output_box.insert("1.0", "Please enter text to translate.")
        return
    try:
        translated = translator.translate(text, src=src, dest=dest)
        output_box.delete("1.0", "end")
        output_box.insert("1.0", translated.text)
    except Exception as e:
        output_box.delete("1.0", "end")
        output_box.insert("1.0", f"Error: {str(e)}")

translate_button = ctk.CTkButton(app, text="Translate", command=translate_text)
translate_button.pack(pady=15)

# --- Run the App ---
app.mainloop()