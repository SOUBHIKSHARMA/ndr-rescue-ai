"""Approved outbound message templates for EN, HI (Devanagari), Hinglish, and TA (Tamil).

Notes:
- Translations should be reviewed by native speakers before production launch.
- No items, COD amounts, or addresses in templates.
- No forbidden promise words (refund, discount, free delivery, waive, etc.).
"""
from app.models.enums import Language, ResponseKind

TEMPLATE_KINDS: dict[str, ResponseKind] = {
    "opening_not_reachable": ResponseKind.OPENING,
    "opening_future_delivery": ResponseKind.OPENING,
    "opening_address_issue": ResponseKind.OPENING,
    "opening_refused": ResponseKind.OPENING,
    "opening_cod_not_ready": ResponseKind.OPENING,
    "ask_slot": ResponseKind.CLARIFY,
    "ask_date": ResponseKind.CLARIFY,
    "offer_dates": ResponseKind.CLARIFY,
    "slot_invalid": ResponseKind.CLARIFY,
    "address_ask_missing": ResponseKind.ADDRESS_ASK,
    "pincode_invalid_format": ResponseKind.PINCODE_REJECT,
    "pincode_not_serviceable": ResponseKind.PINCODE_REJECT,
    "never_ordered_check": ResponseKind.CLARIFY,
    "refusal_recovery": ResponseKind.CLARIFY,
    "confirm_reattempt": ResponseKind.CONFIRM,
    "confirm_address": ResponseKind.CONFIRM,
    "confirm_prepaid_with_link": ResponseKind.CONFIRM,
    "confirm_prepaid_no_link": ResponseKind.CONFIRM,
    "confirm_rto": ResponseKind.CONFIRM,
    "action_failed": ResponseKind.HANDOFF,
    "opt_out_confirm": ResponseKind.OPT_OUT_CONFIRM,
    "close_politely": ResponseKind.CLOSE_POLITELY,
    "redirect": ResponseKind.REDIRECT,
    "no_promise": ResponseKind.NO_PROMISE,
    "reminder": ResponseKind.REMINDER,
    "handoff_no_reply": ResponseKind.HANDOFF,
    "fallback_menu": ResponseKind.FALLBACK,
}

TEMPLATES: dict[str, dict[Language, str]] = {
    "opening_not_reachable": {
        Language.EN: "Hi! We couldn't reach you for your {brand} delivery. Which day (today to {last_day}, no Sunday) and slot (morning/afternoon/evening) works for you?",
        Language.HI: "नमस्ते! आपकी {brand} डिलीवरी के लिए हम संपर्क नहीं कर पाए। कृपया दिन (आज से {last_day}, रविवार छोड़कर) और समय (सुबह/दोपहर/शाम) बताएं।",
        Language.HINGLISH: "Hi! Aapki {brand} delivery ke liye hum contact nahi kar paaye. Kaunsa din (aaj se {last_day}, Sunday nahi) aur slot (morning/afternoon/evening) theek rahega?",
        Language.TA: "வணக்கம்! உங்கள் {brand} டெலிவரிக்கு தொடர்பு கொள்ள முடியவில்லை. எந்த நாள் (இன்று முதல் {last_day}, ஞாயிறு தவிர) மற்றும் நேரம் (காலை/மதியம்/மாலை) சரி?",
    },
    "opening_future_delivery": {
        Language.EN: "Hi! You asked for a later delivery for your {brand} order. Which day (today to {last_day}, no Sunday) and slot (morning/afternoon/evening) should we book?",
        Language.HI: "नमस्ते! आपने अपने {brand} ऑर्डर की बाद की डिलीवरी माँगी थी। कृपया दिन (आज से {last_day}, रविवार छोड़कर) और समय (सुबह/दोपहर/शाम) बताएं।",
        Language.HINGLISH: "Hi! Aapne {brand} order ki later delivery maangi thi. Kaunsa din (aaj se {last_day}, Sunday nahi) aur slot (morning/afternoon/evening) book karein?",
        Language.TA: "வணக்கம்! உங்கள் {brand} ஆர்டரை பிறகு டெலிவரி செய்ய கேட்டீர்கள். எந்த நாள் (இன்று முதல் {last_day}, ஞாயிறு தவிர) மற்றும் நேரம் (காலை/மதியம்/மாலை) பதிவு செய்யலாம்?",
    },
    "opening_address_issue": {
        Language.EN: "Hi! Our courier couldn't locate the address for your {brand} order. Please reply with your house/flat number, a nearby landmark, and your 6-digit pincode.",
        Language.HI: "नमस्ते! हमारे कूरियर को आपके {brand} ऑर्डर का पता नहीं मिल पाया। कृपया मकान/फ्लैट नंबर, पास का लैंडमार्क और 6 अंकों का पिनकोड भेजें।",
        Language.HINGLISH: "Hi! Courier ko aapke {brand} order ka address nahi mila. Kripya house/flat number, paas ka landmark aur 6-digit pincode bhejein.",
        Language.TA: "வணக்கம்! உங்கள் {brand} ஆர்டரின் முகவரியை கூரியர் கண்டறிய முடியவில்லை. வீடு/ஃப்ளாட் எண், அருகிலுள்ள அடையாளம் (landmark), 6 இலக்க பின்கோடை அனுப்பவும்.",
    },
    "opening_refused": {
        Language.EN: "Hi! Your {brand} order wasn't accepted today. Was there an issue? You can pick another day, pay online, or confirm if you'd like it returned.",
        Language.HI: "नमस्ते! आपका {brand} ऑर्डर आज स्वीकार नहीं हुआ। क्या कोई समस्या थी? आप दूसरा दिन चुन सकते हैं, ऑनलाइन भुगतान कर सकते हैं, या वापसी की पुष्टि कर सकते हैं।",
        Language.HINGLISH: "Hi! Aapka {brand} order aaj accept nahi hua. Koi issue tha? Aap dusra din chun sakte hain, online pay kar sakte hain, ya return confirm kar sakte hain.",
        Language.TA: "வணக்கம்! உங்கள் {brand} ஆர்டர் இன்று பெறப்படவில்லை. ஏதேனும் பிரச்சனையா? வேறு நாள் தேர்வு செய்யலாம், ஆன்லைனில் செலுத்தலாம் அல்லது திருப்பி அனுப்ப உறுதிப்படுத்தலாம்.",
    },
    "opening_cod_not_ready": {
        Language.EN: "Hi! Cash wasn't ready for your {brand} delivery. Would you like to pay online using a secure link, or choose another delivery day?",
        Language.HI: "नमस्ते! आपकी {brand} डिलीवरी के लिए नकद तैयार नहीं था। क्या आप सुरक्षित लिंक से ऑनलाइन भुगतान करना चाहेंगे या दूसरा दिन चुनेंगे?",
        Language.HINGLISH: "Hi! Aapki {brand} delivery ke liye cash ready nahi tha. Kya aap secure link se online pay karna chahenge ya dusra din choose karein?",
        Language.TA: "வணக்கம்! உங்கள் {brand} டெலிவரிக்கு பணம் தயாராக இல்லை. பாதுகாப்பான லிங்க் மூலம் ஆன்லைனில் செலுத்தவா அல்லது வேறு நாள் தேர்வு செய்யவா?",
    },
    "ask_slot": {
        Language.EN: "Got {day_label}! Which time slot works best: morning, afternoon, or evening?",
        Language.HI: "{day_label} नोट कर लिया! कौन सा समय ठीक रहेगा: सुबह, दोपहर या शाम?",
        Language.HINGLISH: "{day_label} note kar liya! Kaunsa slot theek rahega: morning, afternoon ya evening?",
        Language.TA: "{day_label} குறிக்கப்பட்டது! எந்த நேரம் சரி: காலை, மதியம் அல்லது மாலை?",
    },
    "ask_date": {
        Language.EN: "Sure! Which day works for you: {options}?",
        Language.HI: "ज़रूर! कौन सा दिन ठीक रहेगा: {options}?",
        Language.HINGLISH: "Sure! Kaunsa din theek rahega: {options}?",
        Language.TA: "சரி! எந்த நாள் வசதியானது: {options}?",
    },
    "offer_dates": {
        Language.EN: "Please pick an available day ({options}) and a slot (morning, afternoon, or evening).",
        Language.HI: "कृपया उपलब्ध दिन ({options}) और समय (सुबह, दोपहर या शाम) चुनें।",
        Language.HINGLISH: "Kripya available din ({options}) aur slot (morning, afternoon ya evening) chunein.",
        Language.TA: "கிடைக்கும் நாள் ({options}) மற்றும் நேரம் (காலை, மதியம், மாலை) தேர்வு செய்யவும்.",
    },
    "slot_invalid": {
        Language.EN: "Sorry, that day or slot isn't available ({reason}). Please pick from: {options} (morning/afternoon/evening).",
        Language.HI: "माफ़ कीजिए, यह दिन या समय उपलब्ध नहीं है ({reason})। कृपया इनमें से चुनें: {options} (सुबह/दोपहर/शाम)।",
        Language.HINGLISH: "Sorry, woh din ya slot available nahi hai ({reason}). Kripya inmein se chunein: {options} (morning/afternoon/evening).",
        Language.TA: "மன்னிக்கவும், அந்த நாள் அல்லது நேரம் கிடைக்கவில்லை ({reason}). இதில் தேர்வு செய்யவும்: {options} (காலை/மதியம்/மாலை).",
    },
    "address_ask_missing": {
        Language.EN: "Thanks! Please also share: {missing}.",
        Language.HI: "धन्यवाद! कृपया यह भी बताएं: {missing}।",
        Language.HINGLISH: "Thanks! Kripya yeh bhi bhejein: {missing}.",
        Language.TA: "நன்றி! தயவுசெய்து இதையும் அனுப்பவும்: {missing}.",
    },
    "pincode_invalid_format": {
        Language.EN: "That pincode looks incomplete. Please send the valid 6-digit pincode.",
        Language.HI: "यह पिनकोड अधूरा लग रहा है। कृपया सही 6 अंकों का पिनकोड भेजें।",
        Language.HINGLISH: "Yeh pincode adhoora lag raha hai. Kripya sahi 6-digit pincode bhejein.",
        Language.TA: "அந்த பின்கோடு முழுமையாக இல்லை. சரியான 6 இலக்க பின்கோடை அனுப்பவும்.",
    },
    "pincode_not_serviceable": {
        Language.EN: "We can't deliver to that pincode right now. Please check and share another serviceable 6-digit pincode.",
        Language.HI: "हम अभी उस पिनकोड पर डिलीवरी नहीं कर सकते। कृपया कोई दूसरा सही 6 अंकों का पिनकोड भेजें।",
        Language.HINGLISH: "Hum abhi us pincode par deliver nahi kar sakte. Kripya dusra serviceable 6-digit pincode check karke bhejein.",
        Language.TA: "அந்த பின்கோட்டிற்கு தற்போது டெலிவரி செய்ய முடியாது. வேறு 6 இலக்க பின்கோடை அனுப்பவும்.",
    },
    "never_ordered_check": {
        Language.EN: "No problem! Sometimes a family member orders using this number. Could you quickly check? If not, reply 'return' and we'll send it back.",
        Language.HI: "कोई बात नहीं! कभी-कभी परिवार का कोई सदस्य इस नंबर से ऑर्डर कर देता है। कृपया जांच लें; यदि आपका नहीं है तो 'return' लिखें।",
        Language.HINGLISH: "Koi baat nahi! Kabhi-kabhi family member is number se order kar dete hain. Check kar lein; agar nahi hai toh 'return' likhein.",
        Language.TA: "பரவாயில்லை! சில நேரங்களில் குடும்பத்தினர் இந்த எண்ணில் ஆர்டர் செய்திருக்கலாம். சரிபார்க்கவும்; உங்கள் ஆர்டர் இல்லை என்றால் 'return' என அனுப்பவும்.",
    },
    "refusal_recovery": {
        Language.EN: "Understood! Before we return it, would you prefer another delivery day or paying online? Reply 'return' to confirm sending it back.",
        Language.HI: "समझ गया! वापसी से पहले, क्या आप दूसरा डिलीवरी दिन या ऑनलाइन भुगतान पसंद करेंगे? वापस भेजने के लिए 'return' लिखें।",
        Language.HINGLISH: "Samajh gaya! Return se pehle, kya aap dusra delivery din ya online pay karna chahenge? Confirm karne ke liye 'return' likhein.",
        Language.TA: "புரிந்தது! திருப்பி அனுப்பும் முன், வேறு நாள் டெலிவரி அல்லது ஆன்லைன் கட்டணம் வேண்டுமா? திருப்பி அனுப்ப 'return' என உறுதிப்படுத்தவும்.",
    },
    "confirm_reattempt": {
        Language.EN: "Done! Your re-delivery is booked for {day_label}, {slot}.",
        Language.HI: "हो गया! आपकी दोबारा डिलीवरी {day_label}, {slot} के लिए बुक हो गई है।",
        Language.HINGLISH: "Done! Aapki re-delivery {day_label}, {slot} ke liye book ho gayi hai.",
        Language.TA: "முடிந்தது! உங்கள் மறு-டெலிவரி {day_label}, {slot} நேரத்திற்கு பதிவு செய்யப்பட்டது.",
    },
    "confirm_address": {
        Language.EN: "Done! Your address has been updated and our courier will re-attempt delivery.",
        Language.HI: "हो गया! आपका पता अपडेट कर दिया गया है और हमारा कूरियर दोबारा प्रयास करेगा।",
        Language.HINGLISH: "Done! Aapka address update ho gaya hai aur courier re-attempt karega.",
        Language.TA: "முடிந்தது! உங்கள் முகவரி புதுப்பிக்கப்பட்டது, கூரியர் மீண்டும் டெலிவரி முயற்சிக்கும்.",
    },
    "confirm_prepaid_with_link": {
        Language.EN: "Done! Here is your secure online payment link: {link}",
        Language.HI: "हो गया! यह रहा आपका सुरक्षित ऑनलाइन भुगतान लिंक: {link}",
        Language.HINGLISH: "Done! Yeh raha aapka secure online payment link: {link}",
        Language.TA: "முடிந்தது! உங்கள் பாதுகாப்பான ஆன்லைன் கட்டண லிங்க்: {link}",
    },
    "confirm_prepaid_no_link": {
        Language.EN: "Done! Your order is switched to prepaid. You'll receive a secure payment link shortly.",
        Language.HI: "हो गया! आपका ऑर्डर प्रीपेड में बदल दिया गया है। आपको जल्द ही सुरक्षित भुगतान लिंक मिलेगा।",
        Language.HINGLISH: "Done! Aapka order prepaid par switch ho gaya hai. Aapko jald hi secure payment link milega.",
        Language.TA: "முடிந்தது! உங்கள் ஆர்டர் ப்ரீபெய்டாக மாற்றப்பட்டது. பாதுகாப்பான கட்டண லிங்க் விரைவில் வரும்.",
    },
    "confirm_rto": {
        Language.EN: "Understood, the order will be returned to the sender. You won't receive further messages about it.",
        Language.HI: "समझ गया, ऑर्डर वापस भेजा जा रहा है। इसके बारे में अब और संदेश नहीं भेजे जाएंगे।",
        Language.HINGLISH: "Samajh gaya, order sender ko return kiya ja raha hai. Iske baare mein aur messages nahi aayenge.",
        Language.TA: "புரிந்தது, ஆர்டர் திருப்பி அனுப்பப்படுகிறது. இதைப் பற்றி இனி செய்திகள் வராது.",
    },
    "action_failed": {
        Language.EN: "I couldn't confirm that update right now. I've flagged it for our support team to follow up.",
        Language.HI: "मैं अभी यह अपडेट पक्का नहीं कर पाया। मैंने इसे हमारी सपोर्ट टीम को भेज दिया है।",
        Language.HINGLISH: "Main abhi yeh update confirm nahi kar paaya. Maine ise support team ko follow-up ke liye bhej diya hai.",
        Language.TA: "இந்த புதுப்பிப்பை தற்போது உறுதிப்படுத்த முடியவில்லை. எங்கள் குழு உங்களைத் தொடர்பு கொள்ளும்.",
    },
    "opt_out_confirm": {
        Language.EN: "You've been opted out and won't receive further messages from us.",
        Language.HI: "आपको हटा दिया गया है। अब आपको हमारी ओर से कोई संदेश नहीं मिलेगा।",
        Language.HINGLISH: "Aapko opt-out kar diya gaya hai. Ab aapko hamari taraf se koi aur message nahi aayega.",
        Language.TA: "உங்கள் எண் நீக்கப்பட்டது. எங்களிடமிருந்து இனி செய்திகள் வராது.",
    },
    "close_politely": {
        Language.EN: "Sorry for the inconvenience. Our support team can help if needed. Ending this conversation here.",
        Language.HI: "असुविधा के लिए क्षमा करें। आवश्यकता होने पर हमारी सपोर्ट टीम मदद कर सकती है। हम यह बातचीत यहीं समाप्त करते हैं।",
        Language.HINGLISH: "Takleef ke liye sorry. Zarurat ho toh hamari support team madad karegi. Hum yeh chat yahin band kar rahe hain.",
        Language.TA: "சிரமத்திற்கு மன்னிக்கவும். தேவைப்பட்டால் எங்கள் உதவி குழு உதவும். இந்த உரையாடலை இத்துடன் முடிக்கிறோம்.",
    },
    "redirect": {
        Language.EN: "I can only help with this delivery. Reply 1 = new day, 2 = pay online, 3 = fix address, 4 = return.",
        Language.HI: "मैं केवल इस डिलीवरी में मदद कर सकता हूँ। 1 = नया दिन, 2 = ऑनलाइन भुगतान, 3 = पता सुधारें, 4 = वापसी।",
        Language.HINGLISH: "Main sirf is delivery mein madad kar sakta hoon. Reply 1 = naya din, 2 = online pay, 3 = address fix, 4 = return.",
        Language.TA: "இந்த டெலிவரி குறித்து மட்டுமே உதவ முடியும். 1 = வேறு நாள், 2 = ஆன்லைன் கட்டணம், 3 = முகவரி மாற்றம், 4 = திருப்பி அனுப்பு.",
    },
    "no_promise": {
        Language.EN: "I can't arrange that here. I can help schedule another delivery day, update the address, or arrange a return.",
        Language.HI: "मैं यहाँ वह व्यवस्था नहीं कर सकता। मैं दूसरा डिलीवरी दिन तय कर सकता हूँ, पता अपडेट कर सकता हूँ या वापसी कर सकता हूँ।",
        Language.HINGLISH: "Main yahan woh arrange nahi kar sakta. Main dusra delivery din, address update ya return arrange kar sakta hoon.",
        Language.TA: "இங்கே அதைச் செய்ய முடியாது. வேறு டெலிவரி நாள், முகவரி மாற்றம் அல்லது திருப்பி அனுப்புவதற்கு உதவ முடியும்.",
    },
    "reminder": {
        Language.EN: "Just checking in on your {brand} delivery. Reply 1 = new day, 2 = pay online, 3 = fix address, 4 = return.",
        Language.HI: "आपकी {brand} डिलीवरी पर एक छोटा सा रिमाइंडर। 1 = नया दिन, 2 = ऑनलाइन भुगतान, 3 = पता सुधारें, 4 = वापसी।",
        Language.HINGLISH: "Aapki {brand} delivery par ek gentle reminder. Reply 1 = naya din, 2 = online pay, 3 = address fix, 4 = return.",
        Language.TA: "உங்கள் {brand} டெலிவரி குறித்த நினைவூட்டல். 1 = வேறு நாள், 2 = ஆன்லைன் கட்டணம், 3 = முகவரி மாற்றம், 4 = திருப்பி அனுப்பு.",
    },
    "handoff_no_reply": {
        Language.EN: "No reply received after reminder; handed to ops team.",
        Language.HI: "रिमाइंडर के बाद कोई उत्तर नहीं मिला; ऑप्स टीम को सौंपा गया।",
        Language.HINGLISH: "Reminder ke baad koi reply nahi mila; ops team ko handoff kiya gaya.",
        Language.TA: "நினைவூட்டலுக்குப் பிறகு பதில் இல்லை; ops குழுவிற்கு அனுப்பப்பட்டது.",
    },
    "fallback_menu": {
        Language.EN: "Sorry, I didn't quite catch that. Reply 1 = new day, 2 = pay online, 3 = fix address, 4 = return.",
        Language.HI: "माफ़ कीजिए, मैं समझ नहीं पाया। 1 = नया दिन, 2 = ऑनलाइन भुगतान, 3 = पता सुधारें, 4 = वापसी।",
        Language.HINGLISH: "Sorry, main samajh nahi paaya. Reply 1 = naya din, 2 = online pay, 3 = address fix, 4 = return.",
        Language.TA: "மன்னிக்கவும், புரியவில்லை. 1 = வேறு நாள், 2 = ஆன்லைன் கட்டணம், 3 = முகவரி மாற்றம், 4 = திருப்பி அனுப்பு.",
    },
}


def render_template(key: str, language: Language, **kwargs: object) -> tuple[str, ResponseKind]:
    lang_map = TEMPLATES[key]
    text = lang_map.get(language) or lang_map[Language.EN]
    return text.format(**kwargs), TEMPLATE_KINDS[key]