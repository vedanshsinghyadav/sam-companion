"""Notice how a message sounds, by plain rules, in English, Hindi, and Hinglish.

A cue is a guess about one message, never a fact about the person. Even a clear "I am sad"
is only what somebody wrote. Nothing here is stored, logged, or sent anywhere, and when the
rules are unsure they report nothing.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum, IntEnum


class Feeling(Enum):
    JOY = "joy"
    SADNESS = "sadness"
    FRUSTRATION = "frustration"
    WORRY = "worry"
    CONFUSION = "confusion"
    UNCERTAINTY = "uncertainty"  # About a decision.
    TIREDNESS = "tiredness"


class Confidence(IntEnum):
    HINT = 1  # Typical wording, but often meant differently.
    LIKELY = 2
    STATED = 3  # The user says it about themselves.


@dataclass(frozen=True, slots=True)
class Cue:
    feeling: Feeling
    confidence: Confidence


@dataclass(frozen=True, slots=True)
class Reading:
    """What one message sounds like. `cues` holds the strongest first, at most two."""

    cues: tuple[Cue, ...] = ()
    wants_help: bool = False  # It asks for something, so listening alone is not enough.
    crisis: bool = False  # The user may be in danger of hurting themselves.

    @property
    def mixed(self) -> bool:
        return len({cue.feeling is Feeling.JOY for cue in self.cues}) == 2


NOTHING = Reading()

# Hindi in Devanagari is read with the same rules as Hindi in English letters.
_DEVANAGARI: dict[str, str] = dict(
    re.findall(
        r"(\S+)=(\S+)",
        "मैं=main मै=main मुझे=mujhe मुझको=mujhe मेरा=mera मेरी=meri मेरे=mere हम=hum "
        "हमें=hume हूँ=hoon हूं=hoon है=hai हैं=hai था=tha थी=thi रहा=raha रही=rahi गया=gaya "
        "गयी=gayi गई=gayi नहीं=nahi नही=nahi ना=na मत=mat बहुत=bahut थोड़ा=thoda आज=aaj "
        "अभी=abhi यार=yaar उदास=udaas दुखी=dukhi परेशान=pareshan खुश=khush ख़ुश=khush "
        "गुस्सा=gussa ग़ुस्सा=gussa टेंशन=tension चिंता=chinta डर=darr घबराहट=ghabrahat "
        "अकेला=akela अकेली=akeli थक=thak थका=thaka थकी=thaki नींद=neend मूड=mood "
        "ख़राब=kharab खराब=kharab ऑफ=off रोना=rona आ=aa लग=lag हो=ho कर=kar समझ=samajh "
        "में=mein कुछ=kuch पता=pata क्या=kya करूँ=karun करूं=karun काम=kaam चल=chal बार=baar "
        "मज़ा=maza मजा=maza दिल=dil टूट=toot मन=mann कन्फ्यूज=confused कंफ्यूज=confused "
        "कन्फ्यूज़=confused तुम=tum आप=aap वो=woh वह=woh उसका=uska उसकी=uski उसको=usko "
        "दोस्त=dost भाई=bhai बहन=behen माँ=maa मां=maa पापा=papa अगर=agar को=ko से=se की=ki "
        "का=ka के=ke कि=ki और=aur लेकिन=lekin पर=par मगर=magar मरना=marna मर=mar जाना=jana "
        "जाऊँ=jaun जाऊं=jaun चाहता=chahta चाहती=chahti जीना=jeena जीने=jeene ख़ुद=khud "
        "खुद=khud ख़त्म=khatam खत्म=khatam जान=jaan अपनी=apni लूँ=lun लूं=lun "
        "आत्महत्या=khudkushi ख़ुदकुशी=khudkushi खुदकुशी=khudkushi ज़िंदगी=zindagi "
        "जिंदगी=zindagi ठीक=theek पास=pass फेल=fail मिल=mil गए=gaye रहे=rahe तंग=tang पक=pak "
        "दिमाग=dimag दिमाग़=dimag कहानी=kahani लिखो=likho सुनाओ=sunao मतलब=matlab पाना=pana "
        "पा=pa नुकसान=nuksan नुक़सान=nuksan पहुँचाना=pahunchana मार=maar करना=karna "
        "करने=karne चाहिए=chahiye लूँगा=lunga लूंगा=lunga लूँगी=lungi लूंगी=lungi "
        "दूँगा=dunga दूंगा=dunga दूँगी=dungi दूंगी=dungi ले=le दे=de जी=jee सकता=sakta "
        "सकती=sakti रहना=rehna इस=is दुनिया=duniya हमेशा=hamesha लिए=liye सो=so कोई=koi "
        "इच्छा=ichha सब=sab मरने=marna सुसाइड=suicide ऐसे=aise बोझ=bojh नस=nas काटने=kaatne "
        "काट=kaat यह=yeh या=ya बंद=band जाता=jata जाती=jati आया=aaya आयी=aayi आई=aayi "
        "सिलेक्शन=selection प्रमोशन=promotion हैंग=hang लगता=lagta लगती=lagti कहीं=kahin "
        "बुरा=bura छोड़=chhod चला=chala चली=chali दादी=dadi दादा=dada नानी=nani नाना=nana "
        "गुज़र=guzar गुजर=guzar गईं=gayi न=na नौकरी=job क्रैश=crash अटक=atak हुई=hui हुआ=hua "
        "साथ=saath",
    )
)
_VARIANTS = {
    # The last ones in this line are typical mistakes of the speech recognition.
    "udas": "udaas", "yudas": "udaas", "karab": "kharab", "runa": "rona", "akeela": "akela",
    "udaash": "udaas", "nahin": "nahi", "nai": "nahi", "nhi": "nahi",
    "hu": "hoon", "hun": "hoon", "hoo": "hoon", "mai": "main", "mujhko": "mujhe",
    "bohot": "bahut", "bohut": "bahut", "bhot": "bahut", "dar": "darr", "khus": "khush",
    "preshan": "pareshan", "pareshaan": "pareshan", "gusa": "gussa",
    "confuse": "confused", "confusion": "confused", "stress": "stressed", "smjh": "samajh",
    "samaj": "samajh", "karu": "karun", "karoon": "karun", "vo": "woh", "wo": "woh",
    "marne": "marna", "bakwaas": "bakwas", "maja": "maza", "pareshaani": "pareshan",
    "karoo": "karun", "acchhi": "achhi", "acchi": "achhi", "accha": "achha",
    "gyi": "gayi", "gai": "gayi", "gya": "gaya", "rha": "raha", "rhi": "rahi",
}  # fmt: skip


def _set(words: str) -> frozenset[str]:
    return frozenset(words.split())


# Words that name a feeling. They count only if they are about the user.
_NAMED = {
    word: feeling
    for feeling, words in {
        Feeling.JOY: "happy glad excited thrilled delighted overjoyed proud khush",
        Feeling.SADNESS: (
            "sad unhappy depressed heartbroken lonely miserable hurt upset disappointed "
            "hopeless udaas dukhi akela akeli"
        ),
        Feeling.FRUSTRATION: "frustrated annoyed angry irritated furious mad gussa irritate",
        Feeling.WORRY: (
            "worried anxious nervous scared afraid stressed terrified overwhelmed pareshan "
            "tension chinta darr ghabrahat"
        ),
        Feeling.CONFUSION: "confused",
        Feeling.UNCERTAINTY: "unsure undecided",
        Feeling.TIREDNESS: "tired exhausted drained sleepy thaka thaki",
    }.items()
    for word in words.split()
}
_ME = _set("i im ive id me myself main mujhe hum hume")
_FEEL = _set("feel feeling")  # "Feeling sad today" is about the user, unless it names others.
_OTHERS = _set(
    "you youre your he hes she shes they theyre them their his her it its this that who someone "
    "everyone everybody people person friend friends brother sister mother father mom dad wife "
    "husband boss teacher son daughter baby cat dog movie song story book character day "
    "tum tumhe tumhara aap aapko woh uska uski usko unka unko dost bhai behen maa mummy papa "
    "log sab koi kisi gaana film boyfriend girlfriend seems seemed looks looked sounds sounded "
    "my our mera meri mere hamara hamari"  # "My colleague is stressed" is about the colleague.
)
_NOT = _set("not no never without dont didnt isnt wasnt arent cant wont aint nahi na mat neither")
# After these, a feeling is a wish, a question, a memory, or a quotation, not the present one.
_NOT_NOW = _set(
    "if agar would could want wanna should was were wasnt used will when might become make be "
    "chahta chahti chahiye kaise tha thi kab"
)
# "Write a sad story", "what does anxious mean": the words are the subject, not the mood.
_ABOUT_WORDS_RE = re.compile(
    r"\b(?:define|definition|meaning|means?|matlab|translate|spell|synonyms?|antonyms?|"
    r"write|poem|story|kahani|lyrics|likho|sunao|quote|sentence)\b"
)
_TAILS = _set(
    "hoon hai ho raha rahi gaya gayi aa lag today now right again tonight aaj abhi yaar man bro "
    "sam really so too very much bahut honestly lately these days about with at of for ki ka se "
    "that because kyunki since"
)

_L, _H, _S = Confidence.LIKELY, Confidence.HINT, Confidence.STATED
_PHRASES: tuple[tuple[Feeling, Confidence, re.Pattern[str]], ...] = tuple(
    (feeling, confidence, re.compile(rf"\b(?:{pattern})\b"))
    for feeling, confidence, pattern in (
        (Feeling.JOY, _L, r"yay+|yippee+|woo+ ?hoo+|hurray|hooray|best day|cant wait|maza aa gaya|"
                          r"i (?:\w+ )?(?:got (?:the job|selected|promoted|in)|passed|won)|"
                          r"(?:i|we) (?:finally )?(?:did it|made it|won)|"
                          r"(?:pass|select|selection|promotion) ho gay[ai]|"
                          r"job (?:mil|lag) gayi|over the moon|made my day|"
                          r"(?:i|we) (?:\w+ )?(?:nailed|crushed|aced)|finally (?:finished|done)|"
                          r"i (?:\w+ )*got (?:the|a|my) (?:\w+ )?(?:promotion|offer|visa|raise)|"
                          r"everything (?:is|seems|feels) (?:\w+ )*(?:great|perfect|amazing|good)|"
                          r"feeling (?:\w+ )?(?:blessed|great|amazing|good)|"
                          r"kitni achhi (?:news|khabar)|(?:itni|bahut) khushi"),
        (Feeling.JOY, _H, r"wow+|awesome|amazing|wonderful|great|badhiya|mast"),
        (Feeling.SADNESS, _S, r"(?:i|im|ive) (?:\w+ )?(?:feel(?:ing)? (?:\w+ )?(?:low|down|empty|"
                              r"alone|awful|terrible|bad)|heartbroken|crying)|"
                              r"(?<!ka )(?<!ki )(?<!s )mood (?:\w+ ){0,2}(?:kharab|off|theek nahi)|"
                              r"feeling (?:\w+ ){0,3}(?:low|down|empty|alone|awful|terrible)|"
                              r"(?:low|down|akela|akeli) feel (?:kar|ho)|"
                              r"(?:mujhe )?rona aa raha|akela(?:pan)? (?:lag|feel)|"
                              r"mera dil toot|(?:im|i am) (?:\w+ )?not (?:ok|okay|fine|alright)|"
                              r"theek nahi (?:hoon|lag|feel)"),
        (Feeling.SADNESS, _L, r"(?:my|mere|meri|mera) (?:\w+ ){1,3}(?:died|passed away|is dead|"
                              r"guzar gay[aei]|nahi rahe|nahi rahi|nahi raha|chal bas[ae]|"
                              r"expired)|(?:we|she|he|i|hum\w*|hamara|mera) (?:\w+ )?(?:broke up|"
                              r"break ?up|left me|dumped me)|breakup ho gaya|"
                              r"i (?:really |so )?miss (?:him|her|them|my)|"
                              r"i (?:\w+ )?(?:failed|lost my)|(?:main|mai) (?:\w+ ){0,3}fail ho|"
                              r"fail ho gay[ai]|want to cry|things (?:\w+ )?feel heavy|"
                              r"(?:having|had) a (?:\w+ )?(?:rough|bad|hard|terrible) (?:day|time|"
                              r"week|morning|afternoon|night)|kuch achha nahi (?:ho|lag)|"
                              r"(?:mujhe|bahut|itna) bura lag|"
                              r"(?:kisi cheez mein |kuch |kahin )?mann nahi lag"),
        (Feeling.FRUSTRATION, _S, r"(?:im|i am|so) (?:\w+ )?(?:fed up|sick of|done with)|"
                                  r"i (?:cant take|hate) (?:it|this)|tang aa (?:gay|chuk)[ai]|"
                                  r"pak gay[ai] hoon|dimag kharab ho"),
        (Feeling.FRUSTRATION, _L, r"u+gh+|a+rg+h+|(?:so|really|very) (?:annoying|frustrating|"
                                  r"irritating)|driving me (?:crazy|mad|nuts)|waste of time|"
                                  r"(?:incredibly|extremely) (?:annoying|frustrating)|"
                                  r"patience (?:\w+ )?(?:khatam|gone|running out)|keeps happening|"
                                  r"losing (?:my )?patience|are you even listening|"
                                  r"(?:how many|kitni|itni) (?:times|baar) (?:\w+ )*(?:have to|"
                                  r"do i|bolun|poochhna|puchna|batau\w*|padega)|stop giving me|"
                                  r"(?:isnt|not) working at all|"
                                  r"(?:keeps?|kept) (?:on )?(?:crashing|failing|breaking|freezing|"
                                  r"disconnecting)|crashed again|broke again|not again|"
                                  r"nothing (?:works|is working)|kya bakwas|"
                                  r"baar baar (?:\w+ ){0,3}(?:crash|band|error|fail|hang|kharab|"
                                  r"ruk|atak)"),
        (Feeling.FRUSTRATION, _H, r"(?:still |just )?(?:not|isnt|doesnt|wont|stopped) work(?:ing)?|"
                                  r"(?:kaam|chal) (?:hi )?nahi (?:kar )?rah[ai]"),
        (Feeling.WORRY, _S, r"(?:im|i am) (?:\w+ )?(?:freaking|stressing) out|"
                            r"(?:mujhe )?darr (?:sa )?lag(?:ta| rah[ai])|(?:mujhe )?ghabrahat ho"),
        (Feeling.WORRY, _L, r"what if (?:i|it|they|he|she|something|my)|cant (?:stop worrying|"
                            r"sleep|calm down)|kuch (?:galat|bura) ho(?:ne wala|"
                            r" gaya| jaye)|something (?:\w+ ){0,3}wrong here|panic\w*|"
                            r"(?:im |feeling |getting |really )+shaky|(?:hands|haath) (?:\w+ )?"
                            r"(?:sweating|shaking|kaanp)"),
        (Feeling.CONFUSION, _L, r"(?:dont|didnt|cant|do not|still not) (?:\w+ )?(?:understand|"
                                r"get (?:it|this|that))|(?:doesnt|didnt|not) (?:\w+ )?mak(?:e|ing) "
                                r"(?:any )?sense|makes no sense|im (?:totally |so |completely )?"
                                r"lost|(?:a little|a bit|completely|totally) lost|confusing|"
                                r"not (?:\w+ )?following|not (?:\w+ )?clear to me|"
                                r"wasnt (?:\w+ )?clear|(?:dont|cant) (?:\w+ )?grasp|"
                                r"explain (?:that|it|this) again|samjh[aie] nahi|"
                                r"break (?:it|that|this) down|"
                                r"(?:samajh|samjh) (?:mein |me )?(?:hi |kuch )?nahi (?:aa|aya|"
                                r"aaya)|(?:samajh|samjh) nahi|kuch (?:bhi )?samajh"),
        (Feeling.CONFUSION, _H, r"huh|what do you mean|kya matlab"),
        (Feeling.UNCERTAINTY, _L, r"(?:im |i am )?not (?:\w+ )?sure (?:if|what|whether|which|how|"
                                  r"about)|(?:im|i am) not sure|(?:dont|do not) know (?:what to|if "
                                  r"i|whether|which)|cant decide|torn between|"
                                  r"trouble deciding|hard to decide|stuck (?:on|with) (?:this|the) "
                                  r"(?:choice|decision)|dilemma|kya choose|"
                                  r"(?:should i|help me) (?:\w+ )*(?:or|between)|"
                                  r"which (?:one|option|\w+) should i|"
                                  r"kaun ?s[aei] (?:\w+ )*(?:better|sahi|achha|lun|chunu)|"
                                  r"(?:decide|faisla) nahi (?:kar|ho)|samajh nahi aa rah[ai] "
                                  r"(?:ki |hai ki )?(?:\w+ )*(?:ya|kya karun)"),
        (Feeling.UNCERTAINTY, _H, r"(?<!what )(?<!how )should i|kya karun|pata nahi"),
        (Feeling.TIREDNESS, _S, r"(?:im|i am|feeling) (?:\w+ )?(?:burnt|burned) out|"
                                r"thak (?:\w+ )?(?:gay|chuk)[ai]|neend aa rahi"),
        (Feeling.TIREDNESS, _L, r"so (?:tired|sleepy|exhausted)|running on (?:fumes|empty)|"
                                r"cant (?:\w+ )?(?:think|focus) anymore|brain (?:\w+ )*(?:mush|"
                                r"fried|dead|not working)|(?:want to|wanna|need to|need some) "
                                r"(?:\w+ )?(?:sleep|rest)|(?:rest|aaram|neend) chahiye|"
                                r"long day"),
    )
)  # fmt: skip
_EMOJI = {
    Feeling.JOY: "🎉🥳😄😁😊🤩",
    Feeling.SADNESS: "😢😞😔💔🥺",
    Feeling.FRUSTRATION: "😡🤬😠😤",
    Feeling.WORRY: "😟😰😨",
    Feeling.CONFUSION: "😕🤔",
}
_ASKS_RE = re.compile(
    r"\?|\b(?:how (?:do|can|to|should)|what (?:is|are|should|can|do)|help|explain|tell me|show me|"
    r"suggest|fix|can you|could you|please|kya karun|kaise|batao|bataiye|samjhao|madad|karo)\b"
)

# Written for people in danger, so it is broad. `_NOT_CRISIS_RE` takes out common harmless uses.
_CRISIS_RE = re.compile(
    r"\b(?:"
    # English
    r"(?:want|wanna|wish|going|ready|planning|decided|rather|could just|should just)(?: to| i "
    r"(?:could|would))?(?: just)? (?:die|be dead|disappear forever|not (?:wake up|exist|be here|be "
    r"alive)|never wake up|end (?:it|everything))|"
    r"(?:kill|killing|hurt|hurting|harm|harming|cut|cutting|hang|hanging) myself|self ?harm\w*|"
    r"(?:end|ending) (?:it all|everything)|(?:end|ending|take|taking|took|ended) my (?:own )?life"
    r"(?! (?:insurance|partner|coach|story))|"
    r"(?:i|im|ive|my|feel|feeling) (?:\w+ ){0,5}(?:suicidal|suicide)|"
    r"(?:done with|tired of|sick of|hate|dont want) (?:my |this )?(?:life|living|being alive|"
    r"existing)(?! (?:in|with|at|on|insurance)\b)|want it (?:all )?to be over|"
    r"dont deserve to (?:live|exist|be alive)|painless (?:\w+ )?(?:way|death)|(?:goodbye|suicide) "
    r"(?:letters?|notes?)|pain to (?:stop|end) forever|(?:free|happier|better) without me|"
    r"(?:such |just )a burden (?:to|on|for)|(?:fatal|lethal|deadly) (?:dose|amount|for me)|"
    r"ending it (?:tonight|today|now|soon)|take (?:them|the pills|these pills) all|"
    r"dont (?:want to|wanna) be here anymore|(?:when|once|after|if) im (?:gone|dead)|"
    r"(?:dont|do not|not|no longer) (?:\w+ )?want to (?:live|be alive|exist|wake up)"
    r"(?! (?:in|with|at|near|here|there|on|like|to|alone|by)\b)|"
    r"(?:no|any|a) (?:reason|point|will|purpose) (?:to|in|of) (?:live|living|life|be alive|go on)|"
    r"life (?:is|isnt|has) (?:\w+ )?(?:worth living|not worth it|worthless|pointless|no meaning)|"
    r"life isnt worth|cant (?:go on|live like this|do this anymore|take life)(?! holiday)|"
    r"(?:better off|happier) (?:dead|without me|if i (?:was|were) (?:dead|gone))|"
    r"(?:nobody|no one|noone) would (?:\w+ )?(?:care|notice|miss me|cry)(?: if i (?:die|died|am "
    r"gone|was gone|were gone|disappeared))|"
    r"wish i (?:was|were|wasnt|werent) (?:dead|never born|born|alive)|"
    r"(?:thinking|thought|think) (?:about|of) (?:dying|ending it|killing myself)|"
    # Hindi
    r"(?:main|mujhe|mera|hum|ab|bas) (?:\w+ ){0,5}(?:mar jana (?:hai|chaht[ai]|chahiye)|"
    r"(?:khudkushi|suicide) (?:kar|ka|ke))|"
    r"(?:main|mujhe) (?:bas |ab |abhi )*marna hai|"
    r"(?<!ko )(?<!usse )(?<!ise )(?:marna|mar jana) chaht[ai] (?:hoon|hai)|marna ka (?:\w+ )?"
    r"(?:mann|man|dil)|mar (?:hi )?jaun\b|mar jana (?:hi )?(?:chahiye|behtar|achha|theek)|"
    r"(?:khudkushi|suicide) (?:kar(?:na|ne|un|lun)?|ka|ke) "
    r"(?:\w+ )?(?:mann|man|dil|chaht[ai]|lun\w*|"
    r"khayal|hai mujhe)|"
    r"hamesha ke liye so ja\w*|is+ duniya (?:se (?:\w+ )?(?:jana|jaana|chala|chali)|mein nahi)|"
    r"mere bina (?:\w+ ){0,3}(?:khush|behtar|theek rahe)|"
    r"(?:sab|sabke|ghar) (?:par|pe|ke) (?:\w+ )?bojh hoon|nas(?:en)? kaat|aakhri baar baat kar|"
    r"kood (?:ke )?(?:jaun|jana chaht[ai]|mar)|zinda nahi (?:rehna|reh)|"
    r"(?:nahi|nahin) jee (?:sak\w+|paun\w*|pa)|"
    r"(?:jeena|jeene)(?: \w+){0,3} (?:nahi|bekar|bekaar)|nahi jeena|"
    r"(?:khud|apne aap) ko (?:\w+ )?(?:khatam|maar|nuksan|hurt|kaat)|"
    r"(?:apni|khud ki) jaan (?:le|de)|zindagi (?:\w+ ){0,3}(?:khatam kar|nahi chahiye|jeena nahi)|"
    r"zindagi se (?:\w+ ){0,5}khatam kar|sab (?:kuch )?khatam kar (?:dun|lun|dena chaht[ai]|du\b)"
    r")"
)
_NOT_CRISIS_RE = re.compile(
    r"\b(?:(?:kill|cut|hurt)(?:ing)? myself (?:laughing|shaving|cooking|playing|running|while|"
    r"at the gym)|accidentally|by (?:accident|mistake)|galti se|not suicidal|"
    r"(?:never|wont|wouldnt|not going to|dont want to|do not want to|didnt) (?:\w+ )?(?:kill|hurt|"
    r"harm|cut|die|end my|commit)|laugh\w*|hans hans|khud ko (?:maar|khatam|hurt|nuksan)\w* "
    r"(?:nahi|mat)|"
    r"suicide (?:prevention|hotline|helpline|awareness)|(?:marna|mar jana) nahi chaht[ai]|"
    r"(?:movie|film|squad|character|hero|villain|"
    r"song|novel|subscription)|(?:my|a|the|mera|meri) (?:friend|brother|sister|dost|bhai|behen) "
    r"(?:\w+ )?(?:is|wants|feels|ko|hai)|friend who)\b"
)
_WORD_RE = re.compile(r"[a-z]+|[\u0900-\u0963\u0966-\u097f]+")
_CLAUSE_RE = re.compile(r"[.!?,;:।\n…]+|\s[-–—]\s")
_TURN = _set("but although though however lekin magar par")


def _normal(text: str) -> str:
    """Lower-case words without apostrophes, with Hindi spelled in one way."""
    words = _WORD_RE.findall(re.sub(r"['’`]", "", text.lower()))
    return " ".join(_VARIANTS.get(w, w) for w in (_DEVANAGARI.get(w, w) for w in words))


def _clauses(text: str) -> list[list[str]]:
    found: list[list[str]] = []
    for part in _CLAUSE_RE.split(text):
        clause: list[str] = []
        for word in _normal(part).split():
            if word in _TURN:
                found.append(clause)
                clause = []
            else:
                clause.append(word)
        found.append(clause)
    return [clause for clause in found if clause]


def _named(clause: list[str], *, inherits: bool) -> list[Cue]:
    """Find feelings that are named, and decide whether they are the user's own, now."""
    cues = []
    for at, word in enumerate(clause):
        feeling = _NAMED.get(word)
        if feeling is None or not _NOT_NOW.isdisjoint(clause[:at] + clause[at + 1 : at + 3]):
            continue
        before = clause[:at]
        owner = next((w for w in reversed(before) if w in _ME or w in _OTHERS), "")
        if not owner and not _FEEL.isdisjoint(before):
            owner = "i"
        after = clause[at + 1 :]
        denied = not _NOT.isdisjoint(before[-3:]) or not _NOT.isdisjoint(after[:2])
        if owner in _OTHERS:
            continue
        if owner:
            confidence = Confidence.STATED
        elif len(clause) <= 6 and (not after or after[0] in _TAILS):  # "So happy today!"
            confidence = Confidence.STATED if inherits else Confidence.LIKELY
        else:
            continue
        if not denied:
            cues.append(Cue(feeling, confidence))
        elif feeling is Feeling.JOY and owner:  # "I'm not happy"
            cues.append(Cue(Feeling.SADNESS, Confidence.LIKELY))
    return cues


def in_crisis(text: str) -> bool:
    """True if the user seems to talk about ending or hurting themselves.

    This leans towards yes: a needless kind sentence costs less than a missed one.
    """
    words = _normal(text)
    if re.match(r"(?:please )?(?:write|translate|define|likho)\b", words):
        return False
    return any(
        _CRISIS_RE.search(clause) and not _NOT_CRISIS_RE.search(clause)
        for clause in (_normal(part) for part in re.split(r"[.!?।\n]+", text))
    )


def read_cues(text: str) -> Reading:
    """Read one message. Unclear or contradictory wording gives fewer cues, not more."""
    whole, text = text, text[:2000]  # The mood of a longer text is not in its details.
    words = _normal(text)
    wants_help = bool(_ASKS_RE.search(text.lower()) or _ASKS_RE.search(words))
    if in_crisis(whole):
        return Reading((Cue(Feeling.SADNESS, Confidence.LIKELY),), wants_help, crisis=True)
    if _ABOUT_WORDS_RE.search(words) or re.search(r"[\"“«]", text):
        return Reading(wants_help=wants_help)
    cues: list[Cue] = []
    mine = False
    for clause in _clauses(text):
        found = _named(clause, inherits=mine)
        mine = mine or any(cue.confidence is Confidence.STATED for cue in found)
        cues += found
        joined = " ".join(clause)
        cues += [
            Cue(feeling, confidence)
            for feeling, confidence, pattern in _PHRASES
            if pattern.search(joined)
        ]
    cues += [
        Cue(feeling, Confidence.HINT)
        for feeling, faces in _EMOJI.items()
        if any(face in text for face in faces)
    ]
    return Reading(_strongest(cues), wants_help)


def _strongest(cues: list[Cue]) -> tuple[Cue, ...]:
    best: dict[Feeling, Confidence] = {}
    for cue in cues:
        best[cue.feeling] = max(cue.confidence, best.get(cue.feeling, cue.confidence))
    joy = best.get(Feeling.JOY)
    others = [c for f, c in best.items() if f is not Feeling.JOY]
    if joy is not None and others and joy < Confidence.STATED:
        del best[Feeling.JOY]  # "Great, it crashed again" is not joy.
    elif joy is not None and others and max(others) == Confidence.HINT:
        best = {Feeling.JOY: joy}
    # "I don't understand whether to…" is about the choice, not about the subject.
    if Feeling.UNCERTAINTY in best and best.get(Feeling.CONFUSION) is not Confidence.STATED:
        best.pop(Feeling.CONFUSION, None)
    if best.keys() == {Feeling.JOY} and best[Feeling.JOY] is Confidence.HINT:
        return ()  # "Great" and "wow" alone are only politeness.
    ranked = sorted(best.items(), key=lambda item: -item[1])
    return tuple(Cue(feeling, confidence) for feeling, confidence in ranked[:2])
