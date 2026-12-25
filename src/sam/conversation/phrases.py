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
    "pc_off": (
        "Controlling the PC is turned off. You can turn it on with: sam pc on",
        "पीसी कंट्रोल बंद है। इसे sam pc on से चालू कर सकते हो।",
        "PC control band hai. Ise sam pc on se chalu kar sakte ho.",
    ),
    "pc_is_on": (
        "PC control is already on.", "पीसी कंट्रोल पहले से चालू है।", "PC control pehle se chalu hai.",
    ),
    "pc_permission": (
        "I can't change that myself; only you can. Type this in a terminal: {note}",
        "यह मैं खुद नहीं बदल सकती, यह सिर्फ़ तुम्हारे हाथ में है। टर्मिनल में यह लिखो: {note}",
        "Yeh main khud nahi badal sakti, yeh sirf tumhare haath mein hai. "
        "Terminal mein yeh likho: {note}",
    ),
    "pc_not_allowed": (
        "You haven't allowed me {note} yet. Type this in a terminal: {command}",
        "तुमने मुझे अभी {note} की इजाज़त नहीं दी है। टर्मिनल में यह लिखो: {command}",
        "Tumne mujhe abhi {note} ki ijazat nahi di hai. "
        "Terminal mein yeh likho: {command}",
    ),
    "pc_unknown": (
        "I don't know which app you mean by {note}, so I opened nothing.",
        "मुझे नहीं पता कि {note} से तुम्हारा मतलब कौन सा ऐप है, इसलिए मैंने कुछ नहीं खोला।",
        "Mujhe nahi pata ki {note} se tumhara matlab kaun sa app hai, isliye maine kuch nahi "
        "khola.",
    ),
    "pc_nothing_done": (
        "I did nothing on your PC just now. Say only open or close, and the name of the app.",
        "मैंने अभी तुम्हारे पीसी पर कुछ नहीं किया। सिर्फ़ open या close, और ऐप का नाम बोलो।",
        "Maine abhi tumhare PC par kuch nahi kiya. Sirf open ya close, aur app ka naam bolo.",
    ),
    "pc_no_permission": ("{note}", "इसकी इजाज़त नहीं है। {note}", "Iski ijazat nahi hai. {note}"),
    "pc_type_it": (
        "This is a bigger step, so a spoken yes is not enough. Please ask me in sam chat.",
        "यह बड़ा काम है, इसलिए बोली हुई हाँ काफ़ी नहीं है। मुझे sam chat में लिखकर बताओ।",
        "Yeh bada kaam hai, isliye boli hui haan kaafi nahi hai. Mujhe sam chat mein likhkar "
        "batao.",
    ),
    "pc_ask": (
        "Should I do exactly this? Say yes or no.",
        "क्या मैं ठीक यही करूँ? हाँ या नहीं बोलो।",
        "Kya main theek yahi karun? Haan ya nahi bolo.",
    ),
    "pc_ask_open": (
        "Should I open {note}? Say yes or no.",
        "क्या मैं {note} खोलूँ? हाँ या नहीं बोलो।",
        "Kya main {note} kholun? Haan ya nahi bolo.",
    ),
    "pc_ask_site": (
        "Should I open {note} in your browser? Say yes or no.",
        "क्या मैं तुम्हारे ब्राउज़र में {note} खोलूँ? हाँ या नहीं बोलो।",
        "Kya main tumhare browser mein {note} kholun? Haan ya nahi bolo.",
    ),
    "pc_ask_close": (
        "Should I close {note}? Say yes or no.",
        "क्या मैं {note} बंद करूँ? हाँ या नहीं बोलो।",
        "Kya main {note} band karun? Haan ya nahi bolo.",
    ),
    "pc_ask_switch": (
        "Should I bring {note} to the front? Say yes or no.",
        "क्या मैं {note} सामने लाऊँ? हाँ या नहीं बोलो।",
        "Kya main {note} saamne laun? Haan ya nahi bolo.",
    ),
    "pc_ask_workflow": (
        "These are the steps: {note}. Should I start? Say yes or no.",
        "ये कदम हैं: {note}। शुरू करूँ? हाँ या नहीं बोलो।",
        "Yeh steps hain: {note}. Shuru karun? Haan ya nahi bolo.",
    ),
    "pc_done_open": ("{note} is open.", "{note} खुल गया।", "{note} khul gaya."),
    "pc_done_close": ("{note} is closed.", "{note} बंद हो गया।", "{note} band ho gaya."),
    "pc_done_switch": ("{note} is in front.", "{note} सामने है।", "{note} saamne hai."),
    "pc_unchecked": (
        "I asked Windows to open {note}, but I can't see whether it worked.",
        "मैंने Windows से {note} खोलने को कहा है, लेकिन देख नहीं सकती कि हुआ या नहीं।",
        "Maine Windows se {note} kholne ko kaha hai, lekin dekh nahi sakti ki hua ya nahi.",
    ),
    "pc_failed": ("That didn't work. {note}", "यह नहीं हुआ। {note}", "Yeh nahi hua. {note}"),
    "pc_again": (
        "I did nothing. {note}", "मैंने कुछ नहीं किया। {note}", "Maine kuch nahi kiya. {note}",
    ),
    "pc_no": (
        "Okay, I won't do it.",
        "ठीक है, मैं यह नहीं करूँगी।",
        "Theek hai, main yeh nahi karungi.",
    ),
    "pc_health": (
        "The processor is at {cpu} percent, memory is {ram} percent full, and drive {drive} has "
        "{free} GB free.",
        "प्रोसेसर {cpu} प्रतिशत पर है, मेमोरी {ram} प्रतिशत भरी है, और {drive} ड्राइव में {free} GB खाली है।",
        "Processor {cpu} percent par hai, memory {ram} percent bhari hai, aur {drive} drive mein "
        "{free} GB khali hai.",
    ),
    "vision_looked": (
        "I took one look at {note}.",
        "मैंने एक बार {note} देखी।",
        "Maine ek baar {note} dekhi.",
    ),
    "vision_window": ("the front window", "सामने वाली विंडो", "saamne wali window"),
    "vision_screen": ("your whole screen", "तुम्हारी पूरी स्क्रीन", "tumhari poori screen"),
    "vision_copied": ("the copied picture", "कॉपी की हुई तस्वीर", "copy ki hui picture"),
    "vision_no_text": (
        "I found no text there. To describe a picture itself, I need the picture part of my AI "
        "model, and it is not installed.",
        "मुझे वहाँ कोई टेक्स्ट नहीं मिला। तस्वीर को समझाने के लिए मेरे AI मॉडल का तस्वीर वाला "
        "हिस्सा चाहिए, जो अभी इंस्टॉल नहीं है।",
        "Mujhe wahan koi text nahi mila. Picture ko samjhane ke liye mere AI model ka picture "
        "wala hissa chahiye, jo abhi install nahi hai.",
    ),
    "vision_no_error": (
        "I don't see an error message there.",
        "मुझे वहाँ कोई एरर मैसेज नहीं दिख रहा।",
        "Mujhe wahan koi error message nahi dikh raha.",
    ),
    "vision_error": (
        "I see this error: {note}",
        "मुझे यह एरर दिख रहा है: {note}",
        "Mujhe yeh error dikh raha hai: {note}",
    ),
    "vision_guess": (
        "I don't know this one for certain, so this is only my guess.",
        "मैं इसे पक्का नहीं जानती, इसलिए यह सिर्फ़ मेरा अंदाज़ा है।",
        "Main ise pakka nahi jaanti, isliye yeh sirf mera andaza hai.",
    ),
    "vision_no_person": (
        "I don't recognize people, and I don't judge how somebody feels or what they are from a "
        "picture.",
        "मैं तस्वीर से लोगों को नहीं पहचानती, और यह अंदाज़ा भी नहीं लगाती कि कोई कैसा महसूस करता है या कौन है।",
        "Main picture se logon ko nahi pehchanti, aur yeh andaza bhi nahi lagati ki koi kaisa "
        "mehsoos karta hai ya kaun hai.",
    ),
    "vision_forgotten": (
        "I have forgotten that picture and its text.",
        "मैंने वह तस्वीर और उसका टेक्स्ट भुला दिया है।",
        "Maine woh picture aur uska text bhula diya hai.",
    ),
    "vision_nothing": (
        "I have no picture in mind right now.",
        "अभी मेरे पास कोई तस्वीर नहीं है।",
        "Abhi mere paas koi picture nahi hai.",
    ),
    "vision_ask_first": (
        "You want me to ask before everything, so please type this in a terminal: {note}",
        "तुम चाहते हो कि मैं हर काम से पहले पूछूँ, इसलिए टर्मिनल में यह लिखो: {note}",
        "Tum chahte ho ki main har kaam se pehle poochun, isliye terminal mein yeh likho: {note}",
    ),
    "vision_unsure": (
        "I did not look. If I should, please say: look at my screen.",
        "मैंने कुछ नहीं देखा। अगर देखना है, तो बोलो: मेरी स्क्रीन देखो।",
        "Maine kuch nahi dekha. Agar dekhna hai, to bolo: meri screen dekho.",
    ),
    "vision_only_this": (
        "I did only this. Please ask for the other thing again.",
        "मैंने सिर्फ़ यही किया। दूसरा काम फिर से बोलो।",
        "Maine sirf yahi kiya. Doosra kaam phir se bolo.",
    ),
    "pc_ask_home_on": (
        "Should I turn on {note}? Say yes or no.",
        "क्या मैं {note} चालू करूँ? हाँ या नहीं बोलो।",
        "Kya main {note} chalu karun? Haan ya nahi bolo.",
    ),
    "pc_ask_home_off": (
        "Should I turn off {note}? Say yes or no.",
        "क्या मैं {note} बंद करूँ? हाँ या नहीं बोलो।",
        "Kya main {note} band karun? Haan ya nahi bolo.",
    ),
    "mic_off": (
        "Okay, the microphone is off now. Press M to turn it on again.",
        "ठीक है, माइक अब बंद है। फिर से चालू करने के लिए M दबाओ।",
        "Theek hai, mic ab band hai. Phir se chalu karne ke liye M dabao.",
    ),
    "pause": (
        "Okay. Call me when you need me. The microphone stays on for that.",
        "ठीक है। ज़रूरत हो तो मुझे बुला लेना। उसके लिए माइक चालू है।",
        "Theek hai. Zaroorat ho to mujhe bula lena. Uske liye mic chalu hai.",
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
