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
    "confirm_feeling": (
        "That's how you feel now, and it may change. Should I still remember: {note}? Say yes "
        "or no.",
        "अभी तुम्हें ऐसा लग रहा है, और यह बदल सकता है। फिर भी याद रखूँ: {note}? हाँ या नहीं बोलो।",
        "Abhi tumhe aisa lag raha hai, aur yeh badal sakta hai. Phir bhi yaad rakhun: {note}? "
        "Haan ya nahi bolo.",
    ),
    "confirm_forget": (
        "Should I delete this note for good: {note}? Say yes or no.",
        "क्या मैं यह बात हमेशा के लिए मिटा दूँ: {note}? हाँ या नहीं बोलो।",
        "Kya main yeh baat hamesha ke liye mita doon: {note}? Haan ya nahi bolo.",
    ),
    "forgotten": (
        "Done, I deleted it from my memory.",
        "ठीक है, मैंने इसे अपनी मेमोरी से मिटा दिया।",
        "Theek hai, maine ise apni memory se mita diya.",
    ),
    "not_forgotten": (
        "Okay, I'll keep it.",
        "ठीक है, मैं इसे याद रखूँगी।",
        "Theek hai, main ise yaad rakhungi.",
    ),
    "nothing_to_forget": (
        "I have no saved note about that.",
        "इस बारे में मेरे पास कोई सेव की हुई बात नहीं है।",
        "Is baare mein mere paas koi save ki hui baat nahi hai.",
    ),
    "forget_all": (
        "Deleting everything is a big step, so I don't do it by voice. You can do it with: sam "
        "memory wipe",
        "सब कुछ मिटाना बड़ा कदम है, इसलिए मैं इसे बोलकर नहीं करती। इसके लिए sam memory wipe है।",
        "Sab kuch mitana bada kadam hai, isliye main ise bolkar nahi karti. Iske liye sam memory "
        "wipe hai.",
    ),
    "identity": (
        "I'm SAM, short for Samriddhi. I'm an AI companion, not a human, and I run on your own "
        "computer.",
        "मैं SAM हूँ, यानी समृद्धि। मैं एक AI companion हूँ, इंसान नहीं, और तुम्हारे ही कंप्यूटर पर चलती हूँ।",
        "Main SAM hoon, yaani Samriddhi. Main ek AI companion hoon, insaan nahi, aur tumhare hi "
        "computer par chalti hoon.",
    ),
    "model": (
        "I'm SAM, an independent project on your own computer. The language model behind my "
        "words comes from others and can be exchanged. Right now it is {note}.",
        "मैं SAM हूँ, तुम्हारे अपने कंप्यूटर पर एक स्वतंत्र प्रोजेक्ट। मेरे शब्दों के पीछे का language model "
        "किसी और ने बनाया है और बदला जा सकता है। अभी वह {note} है।",
        "Main SAM hoon, tumhare apne computer par ek independent project. Mere shabdon ke peeche "
        "ka language model kisi aur ne banaya hai aur badla ja sakta hai. Abhi woh {note} hai.",
    ),
    "mode": (
        "Okay, {note} mode is on for this conversation.",
        "ठीक है, इस बातचीत के लिए {note} mode चालू है।",
        "Theek hai, is baatcheet ke liye {note} mode on hai.",
    ),
    # Fixed, so that it never depends on a model. Numbers: Government of India.
    "crisis": (
        "I'm glad you told me, and I take it seriously. I'm an AI, so please don't stay alone "
        "with this: talk to someone you trust right now. If you are in danger, call {emergency}. "
        "In India, Tele-MANAS listens day and night, free of charge, on {helpline}. You can also "
        "tell me what happened.",
        "अच्छा किया कि तुमने मुझे बताया। मैं इसे गंभीरता से लेती हूँ। मैं एक AI हूँ, इसलिए इसके साथ अकेले "
        "मत रहो: अभी किसी अपने से बात करो। अगर खतरा है, तो {emergency} पर कॉल करो। भारत में "
        "Tele-MANAS दिन-रात मुफ़्त सुनता है, नंबर है {helpline}। तुम मुझे भी बता सकते हो कि क्या हुआ।",
        "Accha kiya ki tumne mujhe bataya. Main ise seriously leti hoon. Main ek AI hoon, isliye "
        "iske saath akele mat raho: abhi kisi apne se baat karo. Agar khatra hai, to {emergency} "
        "par call karo. India mein Tele-MANAS din-raat free sunta hai, number hai {helpline}. "
        "Tum mujhe bhi bata sakte ho ki kya hua.",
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
