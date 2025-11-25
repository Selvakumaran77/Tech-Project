import os
import sys
import time
import threading
import traceback
import datetime
import subprocess
import urllib.parse
import re
from queue import Queue

# add these imports for IMDb scraping
import requests
try:
    from bs4 import BeautifulSoup
    BS4_AVAILABLE = True
except Exception:
    BS4_AVAILABLE = False

PYTUBE_AVAILABLE = False  # pytube library removed

# Azure Speech SDK (optional, more robust in noisy environments)
try:
    import azure.cognitiveservices.speech as speechsdk
    AZURE_SDK_AVAILABLE = True
except Exception:
    AZURE_SDK_AVAILABLE = False

# Core audio / speech
import speech_recognition as sr
import pyttsx3
import webbrowser

# Optional utilities
try:
    import psutil
except Exception:
    psutil = None

try:
    import pyautogui
except Exception:
    pyautogui = None

keyboard = None  # keyboard library removed

pyjokes = None  # pyjokes library removed

# pygame for background music control (removed)
PYGAME_AVAILABLE = False

# ---------------- Configuration ----------------
APP_NAME = "Jarvis-Super"
DEBUG = True
POST_SPEAK_DELAY = 0.9
CALIBRATE_DURATION = 2.5          # increased calibration duration for noisy rooms
USE_DYNAMIC_THRESHOLD = True      # allow dynamic energy threshold during initial calibration
CALIBRATE_AT_STARTUP = True
ENERGY_THRESHOLD_FALLBACK = 300
# read Azure creds from environment as optional high-quality recognizer
AZURE_KEY = os.getenv("AZURE_SPEECH_KEY")
AZURE_REGION = os.getenv("AZURE_SPEECH_REGION")
MUSIC_DIR = r"D:\Music"  # change this to your folder with music
BACKGROUND_TRACK = r"D:\Music\Back In Black.mp3"  # path to Back in Black
USE_GUI = False  # set True to enable simple Tkinter GUI (requires tkinter)
USE_POCKETSPHINX = False  # set True if you installed pocketsphinx for offline recognition
WAKE_WORDS = ("hey jarvis", "jarvis", "wake up jarvis", "Don't leave me Buddy","hello")

# Application paths
SPOTIFY_PATH = rf"C:\Users\{os.getenv('USERNAME')}\AppData\Roaming\Spotify\Spotify.exe"
CHROME_PATH = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
BLUESTACKS_PATH = r"C:\Program Files\BlueStacks_nxt\HD-Player.exe"
GOD_OF_WAR_PATH = r"E:\God of War - Ragnarok\GoWR.exe"

# ---------------- Helper Utilities ----------------

def dbg(msg):
    if DEBUG:
        print(f"[DEBUG] {msg}")


class SafeEngine:
    """Factory wrapper for pyttsx3 engines. Use a fresh engine for each speak call to avoid blocking issues."""
    @staticmethod
    def speak(text, rate=170, voice_index=0):
        try:
            engine = pyttsx3.init()
            engine.setProperty('rate', rate)
            voices = engine.getProperty('voices')
            if voices and len(voices) > voice_index:
                engine.setProperty('voice', voices[voice_index].id)
            if DEBUG:
                print("[TTS]", text)
            engine.say(text)
            engine.runAndWait()
            engine.stop()
            del engine
        except Exception as e:
            print("[TTS error]", e)
            traceback.print_exc()


# ---------------- Audio Controller (Background Music) ----------------
class MusicController:
    def __init__(self, track_path=None):
        self.track = track_path or BACKGROUND_TRACK
        self._lock = threading.Lock()
        self._playing = False
        self._paused = False
        self._volume = 0.8  # 0.0 - 1.0

    def play_loop(self):
        dbg("pygame not available - cannot play background music")
        return

    def stop(self):
        return

    def pause(self):
        return

    def unpause(self):
        return

    def is_playing(self):
        return self._playing

    def set_volume(self, vol):
        self._volume = max(0.0, min(1.0, vol))

def create_folder(name):
    raise NotImplementedError

def delete_folder(name):
    raise NotImplementedError

def search_file(name):
    raise NotImplementedError


# ---------------- Jarvis Core ----------------
class Jarvis:
    def __init__(self):
        self.recognizer = sr.Recognizer()
        self.recognizer.pause_threshold = 0.7
        # start with dynamic threshold enabled for initial calibration then lock it
        self.recognizer.dynamic_energy_threshold = USE_DYNAMIC_THRESHOLD
        self.recognizer.energy_threshold = ENERGY_THRESHOLD_FALLBACK
        self.mic = sr.Microphone()
        self.commands_q = Queue()
        self.music = MusicController(BACKGROUND_TRACK)
        self.running = False
        self._bg_was_playing = False
        # Azure SDK config only if credentials present and sdk available
        self.use_azure = AZURE_SDK_AVAILABLE and AZURE_KEY and AZURE_REGION
        if self.use_azure:
            dbg("Azure Speech SDK available and credentials present. Using Azure for recognition when possible.")

        # Warm up pygame if available
        if PYGAME_AVAILABLE:
            dbg('pygame available for music control')

    def _pause_bg_if_playing(self):
        """Pause background music (and remember state) before listening."""
        try:
            if PYGAME_AVAILABLE and self.music.is_playing():
                self._bg_was_playing = True
                self.music.pause()
            else:
                self._bg_was_playing = False
        except Exception:
            self._bg_was_playing = False

    def _resume_bg_if_needed(self):
        """Resume background music if it was playing before listen."""
        try:
            if PYGAME_AVAILABLE and self._bg_was_playing:
                self.music.unpause()
                self._bg_was_playing = False
        except Exception:
            pass

    def calibrate(self, duration=CALIBRATE_DURATION):
        try:
            with self.mic as source:
                dbg(f"Calibrating mic for {duration}s...")
                self.recognizer.adjust_for_ambient_noise(source, duration=duration)
                self.recognizer.dynamic_energy_threshold = False
                if self.recognizer.energy_threshold < 50:
                    self.recognizer.energy_threshold = ENERGY_THRESHOLD_FALLBACK
                dbg(f"Calibration done. energy_threshold={self.recognizer.energy_threshold}")
        except Exception as e:
            dbg(f"Mic calibration failed: {e}")
            self.recognizer.dynamic_energy_threshold = False
            self.recognizer.energy_threshold = ENERGY_THRESHOLD_FALLBACK

    def listen_once(self, timeout=5, phrase_time_limit=6):
        """
        Listen for user input.
        Background music continues playing (not auto-paused).
        User can manually pause/stop with voice commands.
        """
        # DO NOT pause background music automatically
        # (removed: self._pause_bg_if_playing())

        # Prefer Azure if configured
        if self.use_azure:
            text = self.azure_listen_once(timeout=timeout)
            if text != "none":
                # removed: self._resume_bg_if_needed()
                return text

        # Fallback to speech_recognition
        with self.mic as source:
            dbg(f"Listening (timeout={timeout}, phrase_time_limit={phrase_time_limit}) [SR fallback]")
            try:
                # small ambient noise read before each listen can help if environment changes
                self.recognizer.adjust_for_ambient_noise(source, duration=0.3)
                audio = self.recognizer.listen(source, timeout=timeout, phrase_time_limit=phrase_time_limit)
            except sr.WaitTimeoutError:
                dbg('listen timeout')
                # removed: self._resume_bg_if_needed()
                return 'none'
            except Exception as e:
                dbg(f'listen error: {e}')
                traceback.print_exc()
                # removed: self._resume_bg_if_needed()
                return 'none'

        try:
            res = self.recognizer.recognize_google(audio, language='en-US')
            dbg(f'google: {res}')
            # removed: self._resume_bg_if_needed()
            return res.lower()
        except sr.UnknownValueError:
            dbg('unknown value')
            # removed: self._resume_bg_if_needed()
            return 'none'
        except sr.RequestError as e:
            dbg(f'request error (likely offline): {e}')
            # removed: self._resume_bg_if_needed()
            return 'none'
        except Exception as e:
            dbg(f'recognize error: {e}')
            traceback.print_exc()
            # removed: self._resume_bg_if_needed()
            return 'none'

    def azure_listen_once(self, timeout=6):
        """Use Azure Speech SDK to listen once from default microphone. Returns recognized text or 'none'."""
        try:
            cfg = speechsdk.SpeechConfig(subscription=AZURE_KEY, region=AZURE_REGION)
            cfg.speech_recognition_language = "en-US"
            audio_cfg = speechsdk.audio.AudioConfig(use_default_microphone=True)
            recognizer = speechsdk.SpeechRecognizer(speech_config=cfg, audio_config=audio_cfg)
            # recognize_once_async will return when user stops speaking
            result = recognizer.recognize_once_async().get()
            if result.reason == speechsdk.ResultReason.RecognizedSpeech:
                dbg(f"azure: {result.text}")
                return result.text.lower()
            else:
                dbg(f"azure no match: {result.reason}")
                return "none"
        except Exception as e:
            dbg(f"azure listen error: {e}")
            return "none"

    def speak(self, text, rate=170):
        SafeEngine.speak(text, rate=rate)
        time.sleep(POST_SPEAK_DELAY)

    def detect_wake_and_activate(self):
        """Continuously listens for wake word. When detected, starts background music and enters command loop."""
        self.speak('Say Hey Jarvis to activate me')
        while self.running:
            text = self.listen_once(timeout=6, phrase_time_limit=5)
            if text == 'none':
                continue
            for w in WAKE_WORDS:
                if w in text:
                    dbg('Wake word detected')
                    # respond and start bg music (non-blocking)
                    self.speak('Yes sir, I am here')
                    if PYGAME_AVAILABLE:
                        # start music in thread to avoid blocking
                        threading.Thread(target=self.music.play_loop, daemon=True).start()
                    self.command_loop()
                    break
            time.sleep(0.2)

    def start(self):
        dbg('Jarvis starting')
        self.running = True
        self.calibrate()
        # run wake listener in main thread
        try:
            self.detect_wake_and_activate()
        except KeyboardInterrupt:
            dbg('KeyboardInterrupt, stopping')
            self.stop()
        except Exception as e:
            dbg(f'Error in wake listener: {e}')
            traceback.print_exc()

    def stop(self):
        dbg('Jarvis stopping')
        self.running = False
        try:
            if PYGAME_AVAILABLE:
                self.music.stop()
        except Exception:
            pass
        self.speak('Shutting down. Goodbye sir')

    # ---------------- Local Conversation Handler ----------------
    def local_conversation_handler(self, query):
        """Handle simple conversational responses."""
        q = query.lower()
        
        # Greetings
        if any(x in q for x in ('hello', 'hi', 'hey', 'good morning', 'good afternoon', 'good evening')):
            self.speak('Hello sir, how can I help you?')
            return True
        
        # How are you
        if 'how are you' in q or 'how do you do' in q:
            self.speak('I am functioning perfectly, sir. Thank you for asking.')
            return True
        
        # What is your name
        if 'your name' in q or 'who are you' in q:
            self.speak('I am Jarvis, your personal assistant.')
            return True
        
        # Time and date
        if 'time' in q or 'tell me time' in q:
            t = datetime.datetime.now().strftime("%I:%M %p")
            self.speak(f'The time is {t}')
            return True
        
        if 'what date' in q or 'what is today' in q or 'today date' in q or "date" in q:
            d = datetime.date.today().strftime("%A, %B %d, %Y")
            self.speak(f'Today is {d}')
            return True
        
        return False

    # ---------------- Command handling ----------------
    def command_loop(self):
        # Sub-loop after wake word activation. Returns when user says exit or after inactivity.
        last_heard = time.time()
        timeout_seconds = 120  # auto-exit back to wake-listener after 2 minutes of inactivity
        self.speak('Listening for commands')
        while self.running:
            query = self.listen_once(timeout=8, phrase_time_limit=8)
            if query == 'none':
                # check inactivity timeout
                if time.time() - last_heard > timeout_seconds:
                    dbg('Command loop timeout — returning to wake listener')
                    # optionally pause music
                    # self.music.pause()
                    return
                continue
            last_heard = time.time()
            dbg(f'CMD: {query}')

            # Immediate shutdown phrase handling
            if 'kill yourself' in query or 'terminate yourself' in query or 'shutdown yourself' in query:
                self.speak('As you requested, shutting down now')
                try:
                    if PYGAME_AVAILABLE:
                        self.music.stop()
                except Exception:
                    pass
                # ensure clean stop and exit
                self.stop()
                sys.exit(0)

            # Exit commands — return to wake-listener
            # Check for stop background music FIRST (before generic exit/stop)
            if 'stop background' in query or 'stop music' in query:
                self.handle_stop_bg()
                continue

            # Generic exit commands
            if any(x in query for x in ('exit', 'quit', 'stop', 'goodbye', 'sleep')):
                self.speak('Returning to standby')
                # stop music when exiting command loop
                if PYGAME_AVAILABLE:
                    self.music.stop()
                return

            # Local conversation
            if self.local_conversation_handler(query):
                continue

            # Command routing
            handled = self.route_command(query)
            if not handled:
                self.speak("I didn't understand that command.")

    def route_command(self, query):
        q = query.lower()

        # SING command: "sing <song> [by <artist>]"
        if q.startswith('sing') or q.split()[0] == 'sing':
            self.handle_sing(query)
            return True

        # IMDb / reviews (movies, anime, web series)
        if 'review' in q or 'imdb' in q or 'tell me review' in q:
            self.handle_imdb_review(query)
            return True

        # Background music controls
        if 'play background' in q or 'start background' in q or 'play wake' in q:
            if PYGAME_AVAILABLE:
                threading.Thread(target=self.music.play_loop, daemon=True).start()
                self.speak('Background music started')
            else:
                self.speak('Background music requires pygame library')
            return True

        if 'stop background' in q or 'stop music' in q or 'stop background music' in q:
            return self.handle_stop_bg()

        if 'pass background' in q or 'pause music' in q:
            if PYGAME_AVAILABLE:
                self.music.pause()
                self.speak('Background music paused')
            else:
                self.speak('Pause requires pygame')
            return True

        if 'resume background' in q or 'continue music' in q:
            if PYGAME_AVAILABLE:
                self.music.unpause()
                self.speak('Resumed background music')
            else:
                self.speak('Resume requires pygame')
            return True

        if 'set background volume' in q:
            # expects: set background volume to 50 percent
            try:
                m = re.search(r"(\d+)", q)
                if m:
                    v = int(m.group(1)) / 100.0
                    self.music.set_volume(v)
                    self.speak(f'Background volume set to {int(v*100)} percent')
                    return True
            except Exception:
                pass

        # System status
        if 'system status' in q or 'system information' in q or 'status' == q.strip():
            self.handle_system_status()
            return True

        # Screenshot
        if 'screenshot' in q or 'take screenshot' in q:
            self.handle_screenshot()
            return True

        # Play music from folder
        if 'play music' in q or 'play song' in q:
            self.handle_play_music_folder()
            return True

        # Open music folder
        if 'open music' in q or 'music folder' in q or 'open folder' in q:
            self.handle_open_music_folder()
            return True

        # Spotify playback (app or web)
        if (('play' in q and 'spotify' in q) or 'play on spotify' in q or 'play spotify' in q):
            self.handle_play_spotify(q)
            return True

        # YouTube commands
        if 'play' in q and 'youtube' in q:
            self.handle_youtube_play(q)
            return True

        # Open applications
        if 'open chrome' in q or 'open google' in q:
            self.handle_open_app('chrome')
            return True
        
        if 'open notepad' in q or 'open node pad' in q:
            self.handle_open_app('notepad')
            return True
        
        if 'open calculator' in q or 'open calc' in q:
            self.handle_open_app('calc')
            return True
        
        if 'open spotify' in q:
            self.handle_open_app('spotify')
            return True
        
        if 'open bluestack' in q or 'open bluestacks' in q:
            self.handle_open_app('bluestacks')
            return True
        
        if 'open god of war' in q or 'launch god of war' in q:
            self.handle_open_app('godofwar')
            return True
        
        if 'open youtube' in q:
            self.speak('Opening YouTube')
            webbrowser.open('https://www.youtube.com')
            return True
        
        if 'open incognito' in q or 'incognito mode' in q:
            self.handle_open_incognito()
            return True

        # Generic open/close applications
        if q.startswith('open '):
            target = q.replace('open', '', 1).strip()
            self.handle_open_app(target)
            return True

        if q.startswith('close '):
            target = q.replace('close', '', 1).strip()
            self.handle_close_app(target)
            return True

        # File operations
        if 'create folder' in q:
            self.speak('What name should the folder have?')
            name = self.listen_once(timeout=8, phrase_time_limit=6)
            if name != 'none':
                create_folder(name)
            return True

        if 'delete folder' in q:
            self.speak('Which folder should I delete?')
            name = self.listen_once(timeout=8, phrase_time_limit=6)
            if name != 'none':
                delete_folder(name)
            return True

        if 'search file' in q or 'find file' in q:
            self.speak('Which file name should I search for?')
            name = self.listen_once(timeout=10, phrase_time_limit=8)
            if name != 'none':
                search_file(name)
            return True

        # Jokes
        if 'joke' in q:
            if pyjokes:
                self.speak(pyjokes.get_joke())
            else:
                self.speak('Joke feature requires pyjokes library')
            return True

        # Volume keys via keyboard
        if 'volume up' in q or "increase volume" in q:
            if keyboard:
                for _ in range(4):
                    keyboard.press_and_release('volume up')
                self.speak('Volume increased')
            else:
                self.speak('Keyboard library required for volume control')
            return True

        if 'volume down' in q or "decrease volume" in q:
            if keyboard:
                for _ in range(4):
                    keyboard.press_and_release('volume down')
                self.speak('Volume decreased')
            else:
                self.speak('Keyboard library required for volume control')
            return True

        # Type text
        if q.startswith('type') :
            # normalize: "type" or "type <some text>"
            return self.handle_type_in_notepad(query)

        # Shutdown / restart
        if 'shutdown system' in q or q.strip() == 'shutdown':
            self.speak('Shutting down the system')
            os.system('shutdown /s /t 5')
            sys.exit(0)

        if 'restart system' in q or q.strip() == 'restart':
            self.speak('Restarting the system')
            os.system('shutdown /r /t 5')
            sys.exit(0)

        return False

    # ---------------- Handlers ----------------
    def handle_open_app(self, app_name):
        """Open an application by name."""
        app_name = app_name.lower().strip()
        try:
            if app_name == 'chrome':
                self.speak("Opening Chrome")
                if os.path.exists(CHROME_PATH):
                    os.startfile(CHROME_PATH)
                else:
                    subprocess.Popen("start chrome", shell=True)
            
            elif app_name == 'notepad':
                self.speak("Opening Notepad")
                subprocess.Popen(["notepad"])
            
            elif app_name == 'calc' or app_name == 'calculator':
                self.speak("Opening Calculator")
                subprocess.Popen(["calc"])
            
            elif app_name == 'spotify':
                self.speak("Opening Spotify")
                if os.path.exists(SPOTIFY_PATH):
                    os.startfile(SPOTIFY_PATH)
                else:
                    # Open Spotify web player as fallback
                    try:
                        webbrowser.open("https://open.spotify.com")
                    except Exception:
                        # final fallback: try system start command (may open app if installed)
                        try:
                            subprocess.Popen("start spotify", shell=True)
                        except Exception as e:
                            dbg(f"Failed to open Spotify (web/app): {e}")
                            self.speak("Could not open Spotify")
            
            elif app_name == 'bluestacks':
                self.speak("Opening BlueStacks")
                if os.path.exists(BLUESTACKS_PATH):
                    os.startfile(BLUESTACKS_PATH)
                else:
                    self.speak("BlueStacks path not found")
            
            elif app_name == 'godofwar':
                self.speak("Opening God of War")
                if os.path.exists(GOD_OF_WAR_PATH):
                    os.startfile(GOD_OF_WAR_PATH)
                else:
                    # Try Steam protocol
                    subprocess.Popen("start steam://rungameid/1593500", shell=True)
            
            else:
                self.speak(f"I don't know how to open {app_name}")
        
        except Exception as e:
            dbg(f"Failed to open {app_name}: {e}")
            self.speak(f"Could not open {app_name}")

    def handle_open_incognito(self):
        """Open Chrome in incognito mode."""
        self.speak("Opening Chrome in incognito mode")
        try:
            if os.path.exists(CHROME_PATH):
                subprocess.Popen([CHROME_PATH, "--incognito"])
            else:
                subprocess.Popen("start chrome --incognito", shell=True)
        except Exception as e:
            dbg(f"Failed to open incognito: {e}")
            self.speak("Could not open incognito mode")

    def handle_close_app(self, app_name):
        """Close an application by name."""
        app_name = app_name.lower().strip()
        try:
            os.system(f"taskkill /im {app_name}.exe")
            self.speak(f"Closed {app_name}")
        except Exception as e:
            dbg(f"Failed to close {app_name}: {e}")
            self.speak(f"Could not close {app_name}")

    def handle_youtube_play(self, query):
        """Extract song name and play on YouTube."""
        m = re.search(r"play (.+?) on youtube", query)
        if m:
            what = m.group(1).strip()
        else:
            m2 = re.search(r"play (.+)", query)
            what = m2.group(1).strip() if m2 else ""
            what = re.sub(r" on youtube$", "", what).strip()
        
        if what:
            self.speak(f"Playing {what} on YouTube")
            url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(what)
            webbrowser.open(url)
        else:
            self.speak("What should I play on YouTube?")

    def handle_play_spotify(self, query):
        """Search and play a track/artist on Spotify (app or web)."""
        m = re.search(r"play (.+?) on spotify", query)
        if m:
            what = m.group(1).strip()
        else:
            m2 = re.search(r"play (.+)", query)
            what = m2.group(1).strip() if m2 else ""
            what = re.sub(r" on spotify$", "", what).strip()

        if not what:
            self.speak("What should I play on Spotify?")
            what = self.listen_once(timeout=8, phrase_time_limit=8)
            if what == 'none':
                return

        self.speak(f"Playing {what} on Spotify")
        search_q = what
        try:
            uri = f"spotify:search:{search_q}"
            try:
                subprocess.Popen(f"start {uri}", shell=True)
                return
            except Exception as e:
                dbg(f"Spotify app open failed: {e}")
            # Fallback to web search
            webbrowser.open("https://open.spotify.com/search/" + urllib.parse.quote_plus(search_q))
        except Exception as e:
            dbg(f"handle_play_spotify error: {e}")
            self.speak("Could not open Spotify")

    def handle_stop_bg(self):
        if PYGAME_AVAILABLE:
            self.music.stop()
            self.speak('Background music stopped')
        else:
            self.speak('Background music control requires pygame')
        return True

    def handle_system_status(self):
        if psutil is None:
            self.speak('System utilities require psutil')
            return
        cpu = psutil.cpu_percent(interval=1)
        ram = psutil.virtual_memory().percent
        disk = psutil.disk_usage('/').percent
        self.speak(f'CPU usage is {int(cpu)} percent')
        self.speak(f'RAM usage is {int(ram)} percent')
        self.speak(f'Disk usage is {int(disk)} percent')
        try:
            bat = psutil.sensors_battery()
            if bat:
                self.speak(f'Battery is at {int(bat.percent)} percent')
                if bat.power_plugged:
                    self.speak('Charger is connected')
                else:
                    self.speak('Charger is not connected')
        except Exception:
            pass

    def handle_screenshot(self):
        if pyautogui is None:
            self.speak('Screenshot requires pyautogui')
            return
        path = f"screenshot_{int(time.time())}.png"
        try:
            img = pyautogui.screenshot()
            img.save(path)
            self.speak(f'Screenshot saved as {path}')
        except Exception as e:
            dbg(f'screenshot error: {e}')
            self.speak('Could not take screenshot')

    def handle_play_music_folder(self):
        if not os.path.isdir(MUSIC_DIR):
            self.speak('Music folder not found. Please set MUSIC_DIR in the script')
            return
        files = [f for f in os.listdir(MUSIC_DIR) if f.endswith(('.mp3', '.wav', '.flac', '.ogg'))]
        if not files:
            self.speak('No music files found in the folder')
            return
        import random
        track = os.path.join(MUSIC_DIR, random.choice(files))
        self.speak(f'Playing music from {MUSIC_DIR}')
        if PYGAME_AVAILABLE:
            self.music.track = track
            threading.Thread(target=self.music.play_loop, daemon=True).start()
        else:
            self.speak('Music playback requires pygame library')

    def handle_open_music_folder(self):
        """Open the music folder in Windows Explorer."""
        if not os.path.isdir(MUSIC_DIR):
            self.speak('Music folder not found. Please set MUSIC_DIR in the script')
            return
        try:
            os.startfile(MUSIC_DIR)
            self.speak(f'Opening music folder')
            dbg(f"Opened music folder: {MUSIC_DIR}")
        except Exception as e:
            dbg(f'Failed to open music folder: {e}')
            self.speak('Could not open music folder')

    def handle_imdb_review(self, query):
        """
        Lookup title on IMDb (works for movies, anime, TV/web series) and speak rating,
        short plot and 1-2 user-review snippets. Falls back to opening browser if scraping fails.
        """
        # extract title from common phrasings
        m = re.search(r"(?:review of|review for|imdb review|tell me review of|what is the review of|review ) (.+)", query, re.I)
        title = m.group(1).strip() if m else ""
        if not title:
            self.speak("Which title do you want the review for?")
            title = self.listen_once(timeout=8, phrase_time_limit=6)
            if title == "none":
                return

        title = title.strip().strip('"').strip("'")
        dbg(f"IMDB lookup for: {title}")

        imdb_id = None
        imdb_title = None
        rating = None
        plot = None
        reviews = []

        headers = {"User-Agent": "Mozilla/5.0"}

        try:
            # 1) IMDb search page (works for movies, TV, anime)
            q = urllib.parse.quote_plus(title)
            search_url = f"https://www.imdb.com/find?q={q}&s=tt"
            r = requests.get(search_url, headers=headers, timeout=8)
            html = r.text

            if BS4_AVAILABLE:
                soup = BeautifulSoup(html, "html.parser")
                # prefer title results
                a = soup.select_one("td.result_text a")
                if a and a.get("href"):
                    href = a["href"]
                    m2 = re.search(r"/title/(tt\d+)", href)
                    if m2:
                        imdb_id = m2.group(1)
                        imdb_title = a.get_text(strip=True)
            else:
                m2 = re.search(r'/title/(tt\d+)', html)
                if m2:
                    imdb_id = m2.group(1)

            dbg(f"IMDb search found id={imdb_id}")

            # 2) Fetch title page for rating + plot
            if imdb_id:
                title_url = f"https://www.imdb.com/title/{imdb_id}/"
                r = requests.get(title_url, headers=headers, timeout=8)
                html = r.text
                if BS4_AVAILABLE:
                    soup = BeautifulSoup(html, "html.parser")
                    # rating
                    rv = soup.select_one("span[itemprop='ratingValue']") or soup.select_one("span.AggregateRatingButton__RatingScore")
                    if rv:
                        rating = rv.get_text(strip=True)
                    # plot - several possible selectors
                    p = (soup.select_one("span[data-testid='plot-xl']")
                         or soup.select_one("div.summary_text")
                         or soup.select_one("div.plot_summary .summary_text"))
                    if p:
                        plot = p.get_text(" ", strip=True)
                    else:
                        meta = soup.select_one("meta[name='description']")
                        if meta and meta.get("content"):
                            plot = meta["content"].split(" - ")[0]
                else:
                    m = re.search(r'itemprop="ratingValue">([\d\.]+)<', html)
                    if m:
                        rating = m.group(1)
                    m2 = re.search(r'<meta name="description" content="([^"]+)"', html)
                    if m2:
                        plot = m2.group(1).split(" - ")[0]

                dbg(f"Title page rating={rating} plot={'yes' if plot else 'no'}")

                # 3) Reviews page - get 1-2 top user review snippets
                reviews_url = f"https://www.imdb.com/title/{imdb_id}/reviews"
                r = requests.get(reviews_url, headers=headers, timeout=8)
                html = r.text
                if BS4_AVAILABLE:
                    soup = BeautifulSoup(html, "html.parser")
                    review_divs = soup.select("div.review-container div.text.show-more__control, div.lister-item-content div.text.show-more__control")
                    for d in review_divs[:2]:
                        txt = d.get_text(" ", strip=True)
                        reviews.append(txt)
                else:
                    snippets = re.findall(r'<div class="text show-more__control[^"]*">(.+?)</div>', html, flags=re.S)
                    for s in snippets[:2]:
                        clean = re.sub(r'<[^>]+>', '', s).strip()
                        reviews.append(clean)

                dbg(f"Found {len(reviews)} reviews")
        except Exception as e:
            dbg(f"IMDB fetch error: {e}")
            traceback.print_exc()

        # Speak / fallback
        if imdb_title:
            self.speak(f"Information for {imdb_title}")
        else:
            self.speak(f"Information for {title}")

        if rating:
            self.speak(f"IMDb rating: {rating} out of 10")
        if plot:
            short_plot = (plot[:300] + "...") if len(plot) > 300 else plot
            self.speak(f"Plot summary: {short_plot}")

        if reviews:
            self.speak("Here are a couple of user reviews.")
            for i, rv in enumerate(reviews, start=1):
                short = (rv[:240] + "...") if len(rv) > 240 else rv
                self.speak(f"Review {i}: {short}")
        else:
            # fallback: open browser to IMDb page or search
            if imdb_id:
                webbrowser.open(f"https://www.imdb.com/title/{imdb_id}/reviews")
                self.speak("I opened the IMDb reviews page in your browser.")
            else:
                webbrowser.open("https://www.google.com/search?q=" + urllib.parse.quote_plus(f"{title} imdb reviews"))
                self.speak("Couldn't fetch programmatic reviews. I opened search results in your browser.")
        return

    def handle_sing(self, query):
        """
        If song is in MUSIC_DIR, play it locally. Otherwise search YouTube.
        Fetches lyrics and prints them to terminal synchronized with playback.
        """
        # parse "sing <title> by <artist>" or "sing <title>"
        m = re.search(r"sing\s+(.+?)\s+(?:by|from)\s+(.+)", query, re.I)
        if m:
            title = m.group(1).strip()
            artist = m.group(2).strip()
        else:
            m2 = re.search(r"sing\s+(.+)", query, re.I)
            title = m2.group(1).strip() if m2 else ""
            artist = ""

        if not title:
            self.speak("Which song should I sing?")
            title = self.listen_once(timeout=8, phrase_time_limit=8)
            if title == 'none':
                self.speak("No song provided, cancelling.")
                return

        dbg(f"SING: title='{title}' artist='{artist}'")

        # 1) Check if song exists locally in MUSIC_DIR
        local_track = None
        if os.path.isdir(MUSIC_DIR):
            files = [f for f in os.listdir(MUSIC_DIR) if f.endswith(('.mp3', '.wav', '.flac', '.ogg'))]
            # search for matching filename
            search_term = title.lower()
            for f in files:
                if search_term in f.lower():
                    local_track = os.path.join(MUSIC_DIR, f)
                    dbg(f"SING: found local track {local_track}")
                    break

        # 2) If found locally, play it; otherwise search YouTube
        duration = 180  # fallback
        video_url = None

        if local_track:
            self.speak(f"Playing {title} from your music folder")
            # Play locally using pygame
            if PYGAME_AVAILABLE:
                self.music.track = local_track
                threading.Thread(target=self.music.play_loop, daemon=True).start()
                # Try to get duration
                try:
                    # For local files, estimate duration using pygame
                    duration = 180  # fallback since pygame not available
                    dbg(f"SING: local track duration = {duration}s")
                except Exception as e:
                    dbg(f"SING: couldn't get local duration: {e}")
            else:
                duration = 180  # fallback
            return
        else:
            # Search YouTube
            self.speak(f"Searching YouTube for {title}")
            search_q = f"{title} {artist} official audio" if artist else f"{title} official audio"
            yt_search_url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(search_q)
            try:
                hdr = {"User-Agent": "Mozilla/5.0"}
                r = requests.get(yt_search_url, headers=hdr, timeout=8)
                mvid = re.search(r"watch\?v=(.{11})", r.text)
                if mvid:
                    vid = mvid.group(1)
                    video_url = f"https://www.youtube.com/watch?v={vid}"
                    dbg(f"SING: found video {video_url}")
                    webbrowser.open(video_url)
                    self.speak(f"Playing {title} on YouTube")
                    # pytube library removed
                else:
                    self.speak("Could not find song on YouTube")
            except Exception as e:
                dbg(f"SING: YouTube search failed: {e}")
                self.speak("Could not find song on YouTube")
            return

        # 3) Fetch lyrics
        lyrics = ""
        
        # Try 1: lyrics.ovh API
        if artist and not lyrics:
            try:
                dbg("SING: trying lyrics.ovh...")
                api_url = f"https://api.lyrics.ovh/v1/{urllib.parse.quote_plus(artist)}/{urllib.parse.quote_plus(title)}"
                r = requests.get(api_url, timeout=6)
                if r.status_code == 200:
                    data = r.json()
                    lyrics = data.get("lyrics", "") or ""
                    if lyrics:
                        dbg("SING: lyrics.ovh SUCCESS")
            except Exception as e:
                dbg(f"SING: lyrics.ovh failed: {e}")

        # Try 2: genius.com
        if not lyrics:
            try:
                dbg("SING: trying genius.com...")
                genius_q = urllib.parse.quote_plus(f"{title} {artist}" if artist else title)
                genius_url = f"https://genius.com/search?q={genius_q}"
                hdr = {"User-Agent": "Mozilla/5.0"}
                r = requests.get(genius_url, headers=hdr, timeout=8)
                if BS4_AVAILABLE:
                    soup = BeautifulSoup(r.text, "html.parser")
                    link = soup.select_one("a[href*='/songs/']")
                    if link and link.get("href"):
                        song_url = "https://genius.com" + link["href"]
                        r2 = requests.get(song_url, headers=hdr, timeout=8)
                        soup2 = BeautifulSoup(r2.text, "html.parser")
                        lyric_divs = soup2.select("div[data-lyrics-container='true']")
                        if lyric_divs:
                            lyrics = "\n".join([d.get_text() for d in lyric_divs])
                            if lyrics:
                                dbg("SING: genius.com SUCCESS")
            except Exception as e:
                dbg(f"SING: genius.com failed: {e}")

        # Try 3: azlyrics.com
        if not lyrics:
            try:
                dbg("SING: trying azlyrics.com...")
                azly_q = urllib.parse.quote_plus(f"{title} {artist}" if artist else title)
                azly_url = f"https://www.azlyrics.com/search.php?q={azly_q}"
                hdr = {"User-Agent": "Mozilla/5.0"}
                r = requests.get(azly_url, headers=hdr, timeout=8)
                if BS4_AVAILABLE:
                    soup = BeautifulSoup(r.text, "html.parser")
                    link = soup.select_one("a[href*='/lyrics/']")
                    if link and link.get("href"):
                        song_url = link["href"]
                        r2 = requests.get(song_url, headers=hdr, timeout=8)
                        soup2 = BeautifulSoup(r2.text, "html.parser")
                        content = soup2.select_one("div.container div")
                        if content:
                            divs = content.select("div")
                            if len(divs) > 1:
                                lyrics = divs[-1].get_text()
                                if lyrics:
                                    dbg("SING: azlyrics.com SUCCESS")
            except Exception as e:
                dbg(f"SING: azlyrics.com failed: {e}")

        # Try 4: Google snippet fallback
        if not lyrics:
            try:
                dbg("SING: trying Google lyrics search...")
                lyr_search = urllib.parse.quote_plus(f"{title} {artist} lyrics" if artist else f"{title} lyrics")
                gurl = f"https://www.google.com/search?q={lyr_search}"
                r = requests.get(gurl, headers={"User-Agent": "Mozilla/5.0"}, timeout=8)
                if BS4_AVAILABLE:
                    soup = BeautifulSoup(r.text, "html.parser")
                    nodes = (soup.select("div.BNeawe.tAd8D.AP7Wnd") or 
                            soup.select("div.kno-lc") or 
                            soup.select("span.BNeawe") or [])
                    if nodes:
                        text = " ".join([n.get_text() for n in nodes[:3]])
                        if len(text) > 50:
                            lyrics = text
                            dbg("SING: Google snippet SUCCESS")
            except Exception as e:
                dbg(f"SING: Google search failed: {e}")

        # If still no lyrics, offer browser search
        if not lyrics:
            self.speak("Could not fetch lyrics automatically. Opening browser search.")
            webbrowser.open("https://www.google.com/search?q=" + urllib.parse.quote_plus(f"{title} lyrics"))
            return

        # 4) Normalize and print lyrics
        lines = [ln.strip() for ln in lyrics.splitlines() if ln.strip()]
        if not lines:
            self.speak("Lyrics parsed but empty.")
            return

        per_line = max(0.3, float(duration) / max(1, len(lines)))

        # Print to terminal with timing
        self.speak(f"Printing lyrics for {title}. Duration approx {int(duration)} seconds.")
        print("\n" + "="*70)
        print(f"LYRICS: {title} {f'by {artist}' if artist else ''} ({int(duration)}s)")
        print("="*70 + "\n")
        
        for ln in lines:
            print(ln)
            time.sleep(per_line)

        print("\n" + "="*70)
        self.speak("Lyrics complete.")
        return

    def handle_type_in_notepad(self, query):
        """
        Open Notepad and type text. If the user said "type" alone, ask for the text.
        If the user said "type <text>" the <text> will be typed directly.
        Uses `keyboard` if available, falls back to `pyautogui` or clipboard paste.
        """
        # extract inline text if present
        m = re.match(r'type(?:\s+(.*))?$', query, re.I)
        inline = m.group(1).strip() if m and m.group(1) else ""

        # Open Notepad
        try:
            subprocess.Popen(["notepad"])
        except Exception:
            self.speak("Could not open Notepad")
            return True

        # wait for window to appear and be ready
        time.sleep(0.8)

        # if no inline text, ask user
        if not inline:
            self.speak("What should I type?")
            inline = self.listen_once(timeout=10, phrase_time_limit=20)
            if inline == 'none':
                self.speak("No text received. Cancelling typing.")
                return True

        # perform typing using available method
        try:
            if keyboard:
                keyboard.write(inline)
                self.speak("Typed the text into Notepad")
                return True
            elif pyautogui:
                pyautogui.typewrite(inline, interval=0.02)
                self.speak("Typed the text into Notepad")
                return True
            else:
                # fallback: paste via clipboard if pyperclip available
                try:
                    import pyperclip
                    pyperclip.copy(inline)
                    # send paste keystroke
                    if keyboard:
                        keyboard.press_and_release('ctrl+v')
                    else:
                        # use os.startfile to ensure Notepad has focus, then simulate paste via subprocess (limited)
                        # best-effort: inform user
                        self.speak("Typing libraries not available, text copied to clipboard. Please paste manually.")
                    self.speak("Text copied to clipboard")
                    return True
                except Exception:
                    self.speak("No typing or clipboard library available to type the text automatically.")
                    return True
        except Exception as e:
            dbg(f"type_in_notepad error: {e}")
            self.speak("Failed to type the text")
            return True

# ---------------- END OF CODE ----------------

if __name__ == "__main__":
    jarvis = Jarvis()
    jarvis.start()
