"""Lexicons tuned for Indian esports chat.

Audience reality this encodes: English, Hindi (Devanagari and romanised), Telugu,
Tamil, Kannada, Malayalam, Bengali, and heavy code-mixing. Slang, abbreviations and
player/team names are first-class vocabulary — never treated as misspellings.
"""

from __future__ import annotations

# --------------------------------------------------------------------------
# Sentiment
# --------------------------------------------------------------------------
# Weights are deliberately coarse (±0.4 … ±1.0). The label matters more than the
# magnitude, and a hand-tuned lexicon that is *explainable* beats a black box that
# nobody can debug at 2 a.m. during a live final.

POSITIVE_TERMS: dict[str, float] = {
    # general english
    "good": 0.5, "great": 0.8, "amazing": 0.9, "awesome": 0.9, "excellent": 0.9,
    "love": 0.8, "loved": 0.8, "best": 0.8, "beautiful": 0.7, "perfect": 0.9,
    "nice": 0.5, "happy": 0.7, "brilliant": 0.9, "superb": 0.9, "fantastic": 0.9,
    "enjoy": 0.6, "enjoying": 0.6, "enjoyed": 0.6, "wonderful": 0.8, "solid": 0.5,
    "smooth": 0.5, "clean": 0.5, "quality": 0.5, "respect": 0.6, "deserved": 0.6,
    "congrats": 0.8, "congratulations": 0.8, "proud": 0.8, "legend": 0.8,
    "legendary": 0.9, "goat": 0.9, "king": 0.6, "queen": 0.6, "worth": 0.5,
    # esports slang
    "clutch": 0.9, "insane": 0.8, "sick": 0.7, "cracked": 0.8, "godlike": 1.0,
    "op": 0.6, "pog": 0.8, "poggers": 0.8, "hype": 0.7, "hyped": 0.7, "gg": 0.6,
    "ggs": 0.6, "wp": 0.6, "ace": 0.9, "clutched": 0.9, "carry": 0.6,
    "carried": 0.6, "outplay": 0.8, "outplayed": 0.8, "domination": 0.7,
    "dominating": 0.7, "unstoppable": 0.9, "banger": 0.8, "goated": 0.9,
    "chickendinner": 0.9, "wwcd": 0.9, "rampage": 0.8, "highlight": 0.6,
    "comeback": 0.7, "underrated": 0.5, "smashed": 0.7, "cooking": 0.6,
    # hinglish / romanised hindi
    "mast": 0.8, "badhiya": 0.8, "bhot": 0.4, "bahut": 0.4, "sahi": 0.7,
    "zabardast": 0.9, "shandar": 0.9, "kamaal": 0.9, "jhakaas": 0.9,
    "lajawab": 0.9, "acha": 0.6, "accha": 0.6, "achha": 0.6, "pyaar": 0.8,
    "maza": 0.7, "mazaa": 0.7, "majaa": 0.7, "dhaakad": 0.8, "solid": 0.5,
    "jeet": 0.7, "jeetega": 0.7, "jeeta": 0.7, "shabash": 0.8, "waah": 0.8,
    "wah": 0.8, "kya baat": 0.9, "op hai": 0.8, "faadu": 0.9, "tagda": 0.8,
    # devanagari
    "बढ़िया": 0.8, "शानदार": 0.9, "जबरदस्त": 0.9, "अच्छा": 0.6, "कमाल": 0.9,
    "मस्त": 0.8, "जीत": 0.7, "प्यार": 0.8,
}

NEGATIVE_TERMS: dict[str, float] = {
    # general english
    "bad": -0.6, "worst": -0.9, "terrible": -0.9, "awful": -0.9, "hate": -0.9,
    "boring": -0.7, "trash": -0.8, "garbage": -0.8, "pathetic": -0.9,
    "disappointing": -0.8, "disappointed": -0.8, "poor": -0.6, "sad": -0.6,
    "angry": -0.7, "annoying": -0.7, "useless": -0.8, "waste": -0.7,
    "cringe": -0.7, "nonsense": -0.7, "unfair": -0.7, "biased": -0.7,
    "rigged": -0.8, "scam": -0.9, "fake": -0.7, "shame": -0.7, "flop": -0.7,
    # broadcast / production complaints
    "lag": -0.7, "lagging": -0.7, "laggy": -0.7, "buffering": -0.7,
    "buffer": -0.6, "stutter": -0.6, "freeze": -0.7, "frozen": -0.7,
    "delay": -0.5, "delayed": -0.5, "desync": -0.6, "audio": -0.2,
    "noaudio": -0.8, "nosound": -0.8, "muted": -0.5, "glitch": -0.7,
    "crash": -0.8, "crashed": -0.8, "unwatchable": -0.9, "potato": -0.5,
    "pixelated": -0.6, "blurry": -0.6, "spoiler": -0.4, "ads": -0.4,
    # gameplay negatives
    "throw": -0.7, "threw": -0.7, "choke": -0.7, "choked": -0.7, "noob": -0.6,
    "camper": -0.5, "camping": -0.5, "hacker": -0.9, "hacking": -0.9,
    "cheater": -0.9, "cheating": -0.9, "aimbot": -0.9, "washed": -0.6,
    "overrated": -0.6, "flopped": -0.7, "griefing": -0.7, "toxic": -0.8,
    # hinglish / romanised hindi
    "bakwas": -0.9, "bekar": -0.8, "bekaar": -0.8, "ghatiya": -0.9,
    "faltu": -0.7, "bura": -0.6, "gandaa": -0.8, "ganda": -0.8, "chutiya": -1.0,
    "bhikari": -0.7, "hara": -0.4, "haar": -0.6, "haargaya": -0.7,
    "nikamma": -0.8, "dhokha": -0.8, "bewakoof": -0.7, "pareshan": -0.6,
    "bandkaro": -0.6, "boring hai": -0.7, "kharab": -0.7, "kachra": -0.9,
    # devanagari
    "बकवास": -0.9, "बेकार": -0.8, "घटिया": -0.9, "खराब": -0.7, "हार": -0.6,
    "फालतू": -0.7,
}

INTENSIFIERS: dict[str, float] = {
    "very": 1.5, "super": 1.6, "extremely": 1.8, "really": 1.4, "so": 1.3,
    "too": 1.3, "absolutely": 1.7, "totally": 1.5, "completely": 1.6,
    "insanely": 1.8, "bahut": 1.5, "bhot": 1.5, "bohot": 1.5, "ekdum": 1.6,
    "bilkul": 1.5, "itna": 1.3, "kitna": 1.3, "full": 1.4, "mega": 1.6,
}

DIMINISHERS: dict[str, float] = {
    "slightly": 0.5, "somewhat": 0.6, "kinda": 0.6, "kind": 0.7, "little": 0.6,
    "bit": 0.6, "thoda": 0.6, "thoda sa": 0.5, "barely": 0.4, "hardly": 0.4,
}

NEGATORS: set[str] = {
    "not", "no", "never", "none", "cannot", "cant", "can't", "dont", "don't",
    "doesnt", "doesn't", "isnt", "isn't", "wasnt", "wasn't", "wont", "won't",
    "nahi", "nhi", "mat", "bina", "kabhi nahi", "नहीं", "मत",
}

# Emoji polarity — chat is heavily emoji-driven; ignoring them loses real signal.
EMOJI_SENTIMENT: dict[str, float] = {
    "😂": 0.6, "🤣": 0.6, "😍": 0.9, "❤": 0.8, "❤️": 0.8, "🔥": 0.8, "👏": 0.8,
    "🙌": 0.8, "💪": 0.7, "🏆": 0.9, "🥇": 0.9, "👑": 0.8, "🤩": 0.9, "😎": 0.6,
    "✨": 0.5, "🎉": 0.8, "😁": 0.6, "😊": 0.6, "👍": 0.7, "🫡": 0.5, "🇮🇳": 0.3,
    "😢": -0.6, "😭": -0.5, "💔": -0.8, "😡": -0.9, "🤬": -1.0, "👎": -0.8,
    "🤮": -0.9, "😴": -0.5, "🥱": -0.5, "🙄": -0.6, "😤": -0.6, "💩": -0.9,
    "⚠": -0.3, "❌": -0.5, "🤡": -0.7, "🫤": -0.4, "😐": -0.1,
}

# --------------------------------------------------------------------------
# Keyword extraction
# --------------------------------------------------------------------------

STOPWORDS: set[str] = {
    # english
    "a", "an", "the", "and", "or", "but", "if", "then", "than", "that", "this",
    "these", "those", "is", "are", "was", "were", "be", "been", "being", "am",
    "i", "me", "my", "we", "our", "you", "your", "he", "him", "his", "she",
    "her", "it", "its", "they", "them", "their", "of", "in", "on", "at", "to",
    "for", "with", "by", "from", "as", "about", "into", "over", "after",
    "before", "up", "down", "out", "off", "again", "just", "now", "also",
    "very", "so", "too", "can", "will", "would", "should", "could", "do",
    "does", "did", "done", "have", "has", "had", "get", "got", "go", "going",
    "what", "when", "where", "who", "why", "how", "all", "any", "both", "each",
    "more", "most", "some", "such", "only", "own", "same", "there", "here",
    "u", "ur", "im", "ive", "dont", "doesnt", "isnt", "yeah", "yes", "no",
    "ok", "okay", "oh", "ah", "hmm", "lol", "lmao", "bro", "guys", "guy",
    "pls", "plz", "thx", "ty", "wtf", "omg", "rn", "af", "ngl", "tbh", "fr",
    # hinglish fillers
    "hai", "he", "hain", "ho", "hu", "hun", "hoon", "tha", "thi", "the",
    "kya", "kyu", "kyun", "kaise", "kaisa", "kaha", "kab", "koi", "kuch",
    "sab", "yeh", "ye", "wo", "woh", "vo", "mai", "main", "mujhe", "tum",
    "tumhe", "aap", "apna", "hum", "humne", "unka", "iska", "uska", "se",
    "ka", "ki", "ke", "ko", "me", "mein", "par", "pe", "bhi", "toh", "to",
    "hi", "na", " na", "abe", "arre", "are", "yaar", "yar", "bhai", "bhaiya",
    "dekho", "dekh", "bol", "bolo", "kar", "karo", "karta", "karti", "raha",
    "rahi", "rhe", "rha", "gaya", "gayi", "diya", "liya", "wala", "wali",
    # devanagari fillers
    "है", "हैं", "था", "थी", "और", "का", "की", "के", "को", "में", "से", "पर",
    "यह", "वह", "मैं", "हम", "तुम", "आप", "भी", "तो", "ही", "क्या", "नहीं",
}

# Broadcast/production vocabulary — surfaced separately in analytics because it maps
# to actionable feedback for the ops team.
BROADCAST_TERMS: set[str] = {
    "stream", "streaming", "broadcast", "production", "caster", "casters",
    "commentary", "commentator", "analyst", "desk", "observer", "spectator",
    "camera", "overlay", "graphics", "scoreboard", "leaderboard", "replay",
    "highlight", "transition", "intro", "outro", "audio", "sound", "mic",
    "volume", "quality", "resolution", "bitrate",
    "subtitle", "subtitles", "hindi cast", "english cast", "pov",
    "minimap", "hud", "advertisement", "ads", "sponsor break", "timer",
}
# Note: lag / buffering / latency deliberately live only in TECHNICAL_ISSUE_TERMS.
# Overlapping vocabulary would make "the stream is lagging" tie between
# Broadcast Production and Technical Issues, and the technical reading is the
# actionable one for the ops team.

TECHNICAL_ISSUE_TERMS: set[str] = {
    "lag", "lagging", "laggy", "buffer", "buffering", "freeze", "frozen",
    "stutter", "desync", "crash", "crashed", "glitch", "bug", "black screen",
    "no audio", "noaudio", "no sound", "nosound", "muted", "pixelated",
    "blurry", "480p", "360p", "disconnect", "disconnected", "server down",
    "not loading", "error", "restream", "offline",
}

MEME_TERMS: set[str] = {
    "meme", "memes", "copium", "malding", "ratio", "based", "sus", "sussy",
    "skibidi", "rizz", "npc", "chad", "sigma", "cope", "clown", "bruh",
    "moye moye", "bhai bhai", "aree bhai", "sanam teri kasam", "jhol",
}

SPONSOR_HINT_TERMS: set[str] = {
    "sponsor", "sponsored", "sponsors", "presented by", "powered by",
    "partner", "partners", "brand", "giveaway", "offer", "coupon", "discount",
}

GAME_UPDATE_TERMS: set[str] = {
    "update", "patch", "version", "release", "new map", "new mode", "nerf",
    "buff", "meta", "season", "battlepass", "bp", "royale pass", "rp",
    "download", "maintenance", "servers", "unban", "relaunch",
}

# Seed gazetteers. These are *starting points* — the entity extractor also learns
# frequent capitalised tokens per session, and session metadata (teams/players
# entered by the operator) is merged in at runtime.
TEAM_SEEDS: set[str] = {
    "soul", "godlike", "tsm", "entity", "orangutan", "gods reign", "revenant",
    "hydra", "8bit", "blind esports", "velocity", "team insane", "medal",
    "enigma", "reckoning", "gladiators", "chemin", "autobotz", "numen",
    "walkout", "big brother", "team tamilas", "carnival", "xspark",
    "team xspark", "team soul", "team insidious", "insidious", "vsg",
    "fs esports", "true rippers", "megastars", "skylightz", "nigma galaxy",
    "gujarat tigers", "team forever", "aggressive", "marcos gaming",
}

PLAYER_SEEDS: set[str] = {
    "jonathan", "scout", "mavi", "zgod", "punkk", "sarang", "goblin",
    "owais", "mortal", "viper", "clutchgod", "shadow", "aditya", "manya",
    "spraygod", "neyoo", "joker", "sensei", "ronak", "attanki", "akshat",
    "sid", "hector", "nakul", "regaltos", "thug", "snax", "aman", "admino",
    "shreyansh", "ghatak", "kronten", "payal", "dynamo", "hydra danger",
}

GAME_SEEDS: set[str] = {
    "bgmi", "pubg", "pubgm", "valorant", "csgo", "cs2", "dota", "dota2",
    "lol", "league", "freefire", "free fire", "ffmax", "cod", "codm",
    "apex", "fortnite", "efootball", "fifa", "rocket league", "overwatch",
    "mlbb", "mobile legends", "clash royale", "coc", "brawl stars",
}

SPONSOR_SEEDS: set[str] = {
    "loco", "rooter", "jio", "airtel", "redbull", "red bull", "amd", "intel",
    "asus", "rog", "logitech", "hyperx", "razer", "boat", "noise", "dream11",
    "mpl", "winzo", "gamerji", "krafton", "garena", "riot", "nodwin",
    "skyesports", "villager esports", "upthrust",
}
