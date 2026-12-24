"""Fixed sentences for answers that must not depend on a language model."""

from __future__ import annotations

from sam.core.language import Language

# English, Hindi in Devanagari, Hindi in English letters.
_PHRASES = {
    "cannot_answer": (
        "I heard you, but I can't answer right now.",
        "मैंने सुन लिया, लेकिन मैं अभी जवाब नहीं दे सकती।",
        "Maine sun liya, lekin main abhi jawab nahi de sakti.",
    ),
    "about_what": (
        "About what? Tell me the topic and I'll go on from there.",
        "किस बारे में? विषय बताओ, फिर मैं आगे बताती हूँ।",
        "Kis baare mein? Topic batao, phir main aage batati hoon.",
    ),
    "reset": (
        "Okay, let's start fresh.",
        "ठीक है, नई शुरुआत करते हैं।",
        "Theek hai, nayi shuruaat karte hain.",
    ),
    "confirm": (
        "Should I remember this: {note}? Say yes or no.",
        "क्या मैं यह याद रखूँ: {note}? हाँ या नहीं बोलो।",
        "Kya main yeh yaad rakhun: {note}? Haan ya nahi bolo.",
    ),
    "what_note": (
        "What should I remember? Say: remember that, and then the fact.",
        "क्या याद रखूँ? बोलो: याद रखना कि, और फिर वह बात।",
        "Kya yaad rakhun? Bolo: yaad rakhna ki, aur phir woh baat.",
    ),
    "saved": (
        "Saved in your encrypted memory.",
        "ठीक है, मैंने याद रख लिया।",
        "Theek hai, maine yaad rakh liya.",
    ),
    "not_saved": (
        "Okay, I won't keep it.",
        "ठीक है, मैं इसे याद नहीं रखूँगी।",
        "Theek hai, main ise yaad nahi rakhungi.",
    ),
    "notes": (
        "This is what you asked me to remember: {note}",
        "तुमने मुझे यह याद रखने को कहा था: {note}",
        "Tumne mujhe yeh yaad rakhne ko kaha tha: {note}",
    ),
    "no_notes": (
        "You haven't asked me to remember anything yet.",
        "तुमने अभी तक मुझे कुछ याद रखने को नहीं कहा है।",
        "Tumne abhi tak mujhe kuch yaad rakhne ko nahi kaha hai.",
    ),
    "incognito": (
        "Incognito mode is on, so I'm not using my memory.",
        "इनकॉग्निटो मोड चालू है, इसलिए मैं अपनी मेमोरी इस्तेमाल नहीं कर रही।",
        "Incognito mode on hai, isliye main apni memory use nahi kar rahi.",
    ),
    "not_set_up": (
        "My memory isn't set up yet. You can do it with: sam memory init",
        "मेरी मेमोरी अभी सेट नहीं है। इसे sam memory init से चालू कर सकते हो।",
        "Meri memory abhi set nahi hai. Ise sam memory init se chalu kar sakte ho.",
    ),
    "off": (
        "Memory is turned off in my settings.",
        "सेटिंग में मेरी मेमोरी बंद है।",
        "Settings mein meri memory band hai.",
    ),
    "failed": (
        "My memory has a problem right now. You can check it with: sam memory status",
        "मेरी मेमोरी में अभी दिक्कत है। इसे sam memory status से देख सकते हो।",
        "Meri memory mein abhi dikkat hai. Ise sam memory status se dekh sakte ho.",
    ),
    "secret": (
        "I don't remember anything about passwords, PINs, or card numbers. That's safer.",
        "मैं पासवर्ड, पिन या कार्ड नंबर की बातें याद नहीं रखती। यही सुरक्षित है।",
        "Main password, PIN ya card number ki baatein yaad nahi rakhti. Yahi safe hai.",
    ),
    "too_long": (
        "That's too long to remember by voice. Please give me one short fact.",
        "यह याद रखने के लिए बहुत लंबा है। एक छोटी बात बताओ।",
        "Yeh yaad rakhne ke liye bahut lamba hai. Ek chhoti baat batao.",
    ),
}


def say(name: str, language: Language, **values: str) -> str:
    english, devanagari, roman = _PHRASES[name]
    hindi = devanagari if language.devanagari else roman
    return (english if language.name == "english" else hindi).format(**values)
