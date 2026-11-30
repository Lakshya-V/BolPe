/**
 * Display Language (screen text only). This never changes the voice settings: speech recognition,
 * spoken replies and offer messages follow `preferred_language`, which lives on the server.
 *
 * Customer names, item names, ledger descriptions, spoken previews and other server text are
 * shown as they arrive. So are quoted voice commands, which must stay speakable.
 */
export const UI_LANGUAGES = [
  { id: "hinglish", label: "Hinglish", htmlLang: "hi" },
  { id: "en", label: "English", htmlLang: "en-IN" },
  { id: "hi", label: "हिन्दी", htmlLang: "hi-IN" },
  { id: "ta", label: "தமிழ்", htmlLang: "ta-IN" },
];
export const DEFAULT_UI_LANG = "hinglish";
const STORAGE_KEY = "bolpe_ui_lang";
const COLUMN = Object.fromEntries(UI_LANGUAGES.map((l, index) => [l.id, index]));

export function readUiLang() {
  try {
    const saved = window.localStorage.getItem(STORAGE_KEY);
    return UI_LANGUAGES.some((l) => l.id === saved) ? saved : DEFAULT_UI_LANG;
  } catch {
    return DEFAULT_UI_LANG; // storage blocked
  }
}

/** True once the user has picked a Display Language on this device. */
export function hasSavedUiLang() {
  try {
    return UI_LANGUAGES.some((l) => l.id === window.localStorage.getItem(STORAGE_KEY));
  } catch {
    return false;
  }
}

export function saveUiLang(lang) {
  try {
    window.localStorage.setItem(STORAGE_KEY, lang);
  } catch {
    /* the choice still applies until the app is closed */
  }
}

// key: [hinglish, en, hi, ta]
const STRINGS = {
  // ---- shared
  "nav.home": ["Home", "Home", "होम", "முகப்பு"],
  "nav.customers": ["Customers", "Customers", "ग्राहक", "வாடிக்கையாளர்"],
  "nav.analytics": ["Analytics", "Analytics", "हिसाब", "கணக்கு"],
  "nav.settings": ["Settings", "Settings", "सेटिंग्स", "அமைப்புகள்"],
  "app.offline": ["Server se connect nahi ho paya", "Could not connect to the server", "सर्वर से कनेक्ट नहीं हो पाया", "சர்வருடன் இணைக்க முடியவில்லை"],
  "app.voiceFab": ["Bolkar command dijiye", "Give a voice command", "बोलकर कमांड दीजिए", "குரலில் கட்டளை சொல்லுங்கள்"],
  "common.cancel": ["Cancel", "Cancel", "रद्द करें", "ரத்து"],
  "common.next": ["Aage", "Next", "आगे", "அடுத்து"],
  "common.save": ["Save", "Save", "सेव करें", "சேமி"],
  "common.close": ["Band karein", "Close", "बंद करें", "மூடு"],
  "common.loading": ["Load ho raha hai…", "Loading…", "लोड हो रहा है…", "ஏற்றப்படுகிறது…"],
  "common.speaking": ["BolPe bol raha hai", "BolPe is speaking", "BolPe बोल रहा है", "BolPe பேசுகிறது"],
  "entry.credit": ["Udhaar", "Credit", "उधार", "கடன்"],
  "entry.payment": ["Jama", "Payment", "जमा", "வரவு"],
  "entry.cash": ["Cash", "Cash", "नकद", "ரொக்கம்"],
  "entry.undo": ["Undo", "Undo", "वापसी", "ரத்து"],
  "time.now": ["abhi", "just now", "अभी", "இப்போது"],
  "time.minutes": ["{n} min pehle", "{n} min ago", "{n} मिनट पहले", "{n} நிமிடம் முன்"],
  "time.hours": ["{n} ghante pehle", "{n} hr ago", "{n} घंटे पहले", "{n} மணி நேரம் முன்"],
  "time.yesterday": ["kal", "yesterday", "कल", "நேற்று"],
  "time.days": ["{n} din pehle", "{n} days ago", "{n} दिन पहले", "{n} நாள் முன்"],

  // ---- home
  "home.region": ["Dukaan", "Shop", "दुकान", "கடை"],
  "home.ledger": ["Khata", "Ledger", "खाता", "கணக்கேடு"],
  "home.ownerLedger": ["{owner} · Khata", "{owner} · Ledger", "{owner} · खाता", "{owner} · கணக்கேடு"],
  "home.demoBadge": ["Demo Voice Mode (No API Key Required)", "Demo Voice Mode (No API Key Required)", "डेमो आवाज़ मोड (API key ज़रूरी नहीं)", "டெமோ குரல் (API key வேண்டாம்)"],
  "home.liveCapped": ["Aaj ki live limit poori · built-in voice", "Today's live limit reached · built-in voice", "आज की लाइव सीमा पूरी · बिल्ट-इन आवाज़", "இன்றைய நேரடி வரம்பு முடிந்தது · உள்ளமைந்த குரல்"],
  "home.liveVoice": ["Sarvam live voice", "Sarvam live voice", "Sarvam लाइव आवाज़", "Sarvam நேரடி குரல்"],
  "home.totalRegion": ["Kul udhaar", "Total credit", "कुल उधार", "மொத்த கடன்"],
  "home.outstanding": ["Kul baaki udhaar", "Total outstanding credit", "कुल बाकी उधार", "மொத்த நிலுவைக் கடன்"],
  "home.withDues": ["{n} customers par baaki", "Customers with dues: {n}", "{n} ग्राहकों पर बाकी", "நிலுவை உள்ள வாடிக்கையாளர்: {n}"],
  "home.today": ["Aaj: {credit} udhaar · {paid} jama", "Today: {credit} credit · {paid} received", "आज: {credit} उधार · {paid} जमा", "இன்று: {credit} கடன் · {paid} வரவு"],
  "home.todayCash": ["Aaj ki cash bikri: {amount}", "Today's cash sales: {amount}", "आज की नकद बिक्री: {amount}", "இன்றைய ரொக்க விற்பனை: {amount}"],
  "home.heroRegion": ["Boliye ya likhiye", "Speak or type", "बोलिए या लिखिए", "பேசுங்கள் அல்லது எழுதுங்கள்"],
  "home.micLabel": ["बोलिए / Speak", "Speak", "बोलिए", "பேசுங்கள்"],
  "home.micStart": ["Bolkar entry likhiye", "Speak an entry", "बोलकर एंट्री लिखिए", "பேசி பதிவு செய்யுங்கள்"],
  "home.micStop": ["Recording rokein", "Stop recording", "रिकॉर्डिंग रोकें", "பதிவை நிறுத்து"],
  "home.micHint": ["Max {n} second · Hindi, Hinglish, Tamil", "Max {n} seconds · Hindi, Hinglish, Tamil", "अधिकतम {n} सेकंड · हिन्दी, Hinglish, तमिल", "{n} வினாடி · இந்தி, Hinglish, தமிழ்"],
  "home.listening": ["Sun rahe hain… dobara dabakar rokiye", "Listening… tap again to stop", "सुन रहे हैं… रोकने के लिए दोबारा दबाइए", "கேட்கிறோம்… நிறுத்த மீண்டும் அழுத்துங்கள்"],
  "home.examples": ["Example prompts", "Example prompts", "उदाहरण", "எடுத்துக்காட்டுகள்"],
  "home.placeholder": ["Ya likhiye: Ramesh ko 2 kilo cheeni", "Or type: Ramesh ko 2 kilo cheeni", "या लिखिए: रमेश को 2 किलो चीनी", "உதா. ரமேஷ்க்கு 2 கிலோ சர்க்கரை"],
  "home.entryLabel": ["Entry likhiye", "Type an entry", "एंट्री लिखिए", "பதிவை எழுதுங்கள்"],
  "home.sampleCommands": ["Sample commands", "Sample commands", "उदाहरण कमांड", "மாதிரி கட்டளைகள்"],
  "home.sending": ["Awaaz bhej rahe hain…", "Sending audio…", "आवाज़ भेज रहे हैं…", "ஒலி அனுப்பப்படுகிறது…"],
  "home.thinking": ["Samajh rahe hain…", "Thinking…", "समझ रहे हैं…", "யோசிக்கிறோம்…"],
  "home.listeningAuto": ["Sun rahe hain… bolna band karte hi bhej denge", "Listening… sends when you stop speaking", "सुन रहे हैं… बोलना रोकते ही भेज देंगे", "கேட்கிறோம்… பேசி முடித்ததும் அனுப்பப்படும்"],
  "home.send": ["Bhejiye", "Send", "भेजिए", "அனுப்பு"],
  "home.cashSale": ["+ Cash Sale", "+ Cash Sale", "+ नकद बिक्री", "+ ரொக்க விற்பனை"],
  "home.recent": ["Haal ki entries", "Recent activity", "हाल की एंट्री", "சமீபத்திய பதிவுகள்"],
  "home.recentCount": ["{n} nayi", "Latest {n}", "{n} नई", "புதியவை {n}"],
  "home.empty": ["Abhi koi entry nahi", "No entries yet", "अभी कोई एंट्री नहीं", "இன்னும் பதிவு இல்லை"],
  "home.paymentFallback": ["Payment", "Payment", "भुगतान", "பணம் செலுத்தியது"],
  "home.goodsFallback": ["Saman", "Goods", "सामान", "பொருள்"],
  "home.undoPrefix": ["Undo · ", "Undo · ", "वापसी · ", "ரத்து · "],
  "home.newBalance": ["{name} · naya balance {amount}", "{name} · new balance {amount}", "{name} · नया बैलेंस {amount}", "{name} · புதிய இருப்பு {amount}"],
  "home.cashSaved": ["Cash Sale {amount}", "Cash Sale {amount}", "नकद बिक्री {amount}", "ரொக்க விற்பனை {amount}"],
  "undo.saved": ["Entry likh di ✓", "Entry saved ✓", "एंट्री लिख दी ✓", "பதிவு சேமிக்கப்பட்டது ✓"],
  "undo.button": ["Undo ({n}s)", "Undo ({n}s)", "वापस लें ({n}s)", "திரும்பப் பெறு ({n}s)"],
  "demo.title": ["Quick demo", "Quick demo", "झटपट डेमो", "விரைவு டெமோ"],
  "demo.count": ["{n} examples", "{n} examples", "{n} उदाहरण", "{n} எடுத்துக்காட்டுகள்"],
  "demo.edit": ["Edit", "Edit", "बदलें", "திருத்து"],
  "demo.editLabel": ["Edit: {label}", "Edit: {label}", "बदलें: {label}", "திருத்து: {label}"],

  // ---- voice pop-ups
  "confirm.title": ["Confirm karein?", "Confirm?", "पक्का करें?", "உறுதி செய்யவா?"],
  "confirm.cashTitle": ["Cash Sale — No Udhaar", "Cash Sale — No Credit", "नकद बिक्री — उधार नहीं", "ரொக்க விற்பனை — கடன் இல்லை"],
  "confirm.newCustomer": ["Naya customer", "New customer", "नया ग्राहक", "புதிய வாடிக்கையாளர்"],
  "confirm.lowConfidence": ["Awaaz thodi saaf nahi thi ({n}%) — amber rakam dhyaan se dekhiye.", "The audio was not very clear ({n}%) — check the amber amounts carefully.", "आवाज़ थोड़ी साफ़ नहीं थी ({n}%) — पीली रकम ध्यान से देखिए।", "குரல் தெளிவாக இல்லை ({n}%) — மஞ்சள் நிறத் தொகையைக் கவனமாகப் பாருங்கள்."],
  "confirm.cashReceived": ["Cash mila", "Cash received", "नकद मिला", "ரொக்கம் பெறப்பட்டது"],
  "confirm.noLedger": ["Kisi ka khata nahi badlega", "No customer ledger changes", "किसी का खाता नहीं बदलेगा", "யாருடைய கணக்கும் மாறாது"],
  "confirm.oldBalance": ["Purana balance", "Old balance", "पुराना बैलेंस", "பழைய இருப்பு"],
  "confirm.newBalance": ["Naya balance", "New balance", "नया बैलेंस", "புதிய இருப்பு"],
  "confirm.replyLabel": ["Haan ya nahi boliye", "Say yes or no", "हाँ या नहीं बोलिए", "ஆம் அல்லது இல்லை சொல்லுங்கள்"],
  "confirm.yes": ["Haan, likho", "Yes, save", "हाँ, लिखो", "ஆம், பதிவு செய்"],
  "confirm.saving": ["Likh rahe hain…", "Saving…", "लिख रहे हैं…", "பதிவாகிறது…"],
  "ear.speaking": ["🔊 Sunaa rahe hain… uske baad ‘Haan’ ya ‘Cancel’ boliye", "🔊 Reading it out… then say ‘Haan’ or ‘Cancel’", "🔊 सुना रहे हैं… उसके बाद ‘Haan’ या ‘Cancel’ बोलिए", "🔊 வாசிக்கிறோம்… பிறகு ‘Haan’ அல்லது ‘Cancel’ சொல்லுங்கள்"],
  "ear.listening": ["🎙 Sun rahe hain — ‘Haan / Likho’ ya ‘Nahi / Cancel’ boliye", "🎙 Listening — say ‘Haan / Likho’ or ‘Nahi / Cancel’", "🎙 सुन रहे हैं — ‘Haan / Likho’ या ‘Nahi / Cancel’ बोलिए", "🎙 கேட்கிறோம் — ‘Haan / Likho’ அல்லது ‘Nahi / Cancel’ சொல்லுங்கள்"],
  "ear.waiting": ["Mic button dabakar dobara boliye, ya neeche tap kijiye", "Tap the mic to speak again, or tap below", "माइक बटन दबाकर दोबारा बोलिए, या नीचे टैप कीजिए", "மைக்கை அழுத்தி மீண்டும் பேசுங்கள், அல்லது கீழே தட்டுங்கள்"],
  "pick.title": ["Kaun sa customer?", "Which customer?", "कौन सा ग्राहक?", "எந்த வாடிக்கையாளர்?"],
  "new.name": ["Naam", "Name", "नाम", "பெயர்"],
  "new.mobile": ["Mobile (optional)", "Mobile (optional)", "मोबाइल (वैकल्पिक)", "மொபைல் (விருப்பம்)"],
  "new.namePlaceholder": ["Customer ka naam", "Customer's name", "ग्राहक का नाम", "வாடிக்கையாளரின் பெயர்"],
  "new.phonePlaceholder": ["10 ank ka mobile, jaise 98765 43210", "10-digit mobile, e.g. 98765 43210", "10 अंकों का मोबाइल, जैसे 98765 43210", "10 இலக்க மொபைல், உதா. 98765 43210"],
  "add.button": ["+ Naya customer", "+ Add customer", "+ नया ग्राहक", "+ புதிய வாடிக்கையாளர்"],
  "add.save": ["Save karein", "Save", "सेव करें", "சேமி"],
  "add.needName": ["Customer ka naam daaliye", "Enter the customer's name", "ग्राहक का नाम डालिए", "வாடிக்கையாளரின் பெயரை உள்ளிடுங்கள்"],
  "add.saved": ["{name} khate mein jud gaye", "{name} added to the ledger", "{name} खाते में जुड़ गए", "{name} கணக்கில் சேர்க்கப்பட்டார்"],
  "form.speaking": ["🔊 Sawaal sunaa rahe hain…", "🔊 Asking…", "🔊 सवाल सुना रहे हैं…", "🔊 கேள்வி கேட்கிறோம்…"],
  "form.listening": ["🎙 Sun rahe hain — boliye", "🎙 Listening — speak now", "🎙 सुन रहे हैं — बोलिए", "🎙 கேட்கிறோம் — பேசுங்கள்"],
  "form.waiting": ["Mic button dabakar dobara boliye, ya neeche tap / type kijiye", "Tap the mic to speak again, or tap / type", "माइक दबाकर दोबारा बोलिए, या टैप / टाइप कीजिए", "மைக்கை அழுத்தி மீண்டும் பேசுங்கள், அல்லது தட்டவும் / எழுதவும்"],
  "form.micLabel": ["Boliye", "Speak", "बोलिए", "பேசுங்கள்"],
  "new.no": ["Nahi", "No", "नहीं", "வேண்டாம்"],
  "new.yes": ["Haan, jodiye", "Yes, add", "हाँ, जोड़िए", "ஆம், சேர்"],
  "amount.title": ["Rate save nahi hai", "No saved rate", "रेट सेव नहीं है", "விலை சேமிக்கப்படவில்லை"],
  "answer.title": ["Jawab", "Answer", "जवाब", "பதில்"],
  "answer.ok": ["Theek hai", "OK", "ठीक है", "சரி"],

  // ---- cash sale sheet
  "cash.item": ["Item (optional)", "Item (optional)", "सामान (वैकल्पिक)", "பொருள் (விருப்பம்)"],
  "cash.amountOnly": ["Sirf rakam", "Amount only", "सिर्फ़ रकम", "தொகை மட்டும்"],
  "cash.quantity": ["Quantity ({unit})", "Quantity ({unit})", "मात्रा ({unit})", "அளவு ({unit})"],
  "cash.amountOrRate": ["Rakam ₹ (khaali = saved rate)", "Amount ₹ (blank = saved rate)", "रकम ₹ (खाली = सेव रेट)", "தொகை ₹ (காலி = சேமித்த விலை)"],
  "cash.amount": ["Rakam ₹", "Amount ₹", "रकम ₹", "தொகை ₹"],
  "cash.qtyPlaceholder": ["jaise 2", "e.g. 2", "जैसे 2", "உதா. 2"],
  "cash.amountPlaceholder": ["jaise 150", "e.g. 150", "जैसे 150", "உதா. 150"],
  "amount.placeholder": ["jaise 220", "e.g. 220", "जैसे 220", "உதா. 220"],

  // ---- customers
  "customers.count": ["{n} log khate mein", "People in the ledger: {n}", "खाते में {n} लोग", "கணக்கில் {n} பேர்"],
  "customers.filterRegion": ["Khojein aur filter", "Search and filter", "खोजें और फ़िल्टर", "தேடல் மற்றும் வடிகட்டி"],
  "customers.search": ["Naam, रमेश, ரமேஷ், B-12…", "Name, रमेश, ரமேஷ், B-12…", "नाम, रमेश, ரமேஷ், B-12…", "பெயர், रमेश, ரமேஷ், B-12…"],
  "customers.searchLabel": ["Customer khojiye", "Search customers", "ग्राहक खोजिए", "வாடிக்கையாளரைத் தேடுங்கள்"],
  "customers.doorstep": ["Doorstep / House-No Collection", "Doorstep / House-No Collection", "घर-घर वसूली / मकान नंबर", "வீடு தேடி வசூல் / வீட்டு எண்"],
  "customers.doorstepHint": ["Ghar jaakar vasooli · bina phone wale customers", "Collect at home · customers without a phone", "घर जाकर वसूली · बिना फ़ोन वाले ग्राहक", "வீட்டிற்கே சென்று வசூல் · ஃபோன் இல்லாதவர்கள்"],
  "customers.list": ["Khata list", "Ledger list", "खाता सूची", "கணக்குப் பட்டியல்"],
  "customers.byHouse": ["ghar ke number se", "by house number", "मकान नंबर से", "வீட்டு எண் வரிசை"],
  "customers.byDue": ["sabse zyada baaki pehle", "highest dues first", "सबसे ज़्यादा बाकी पहले", "அதிக நிலுவை முதலில்"],
  "customers.none": ["Koi customer nahi mila", "No customers found", "कोई ग्राहक नहीं मिला", "வாடிக்கையாளர் யாரும் இல்லை"],
  "customers.noPhone": ["Phone nahi", "No phone", "फ़ोन नहीं", "ஃபோன் இல்லை"],
  "customers.remindedToday": ["Reminded today", "Reminded today", "आज याद दिलाया", "இன்று நினைவூட்டப்பட்டது"],
  "customers.remindedDays": ["Reminded {n} days ago", "Reminded {n} days ago", "{n} दिन पहले याद दिलाया", "{n} நாள் முன் நினைவூட்டப்பட்டது"],
  "customers.advance": ["{amount} adv", "{amount} adv", "{amount} एडवांस", "{amount} முன்பணம்"],
  "customers.reminder": ["Reminder", "Reminder", "याद दिलाएँ", "நினைவூட்டு"],
  "customers.addPhone": ["Phone jodiye", "Add phone", "फ़ोन जोड़िए", "ஃபோன் சேர்"],
  "phone.title": ["{name} ka phone", "{name}'s phone", "{name} का फ़ोन", "{name} - ஃபோன் எண்"],
  "phone.label": ["Mobile number", "Mobile number", "मोबाइल नंबर", "மொபைல் எண்"],
  "phone.speak": ["Number boliye", "Speak the number", "नंबर बोलिए", "எண்ணைச் சொல்லுங்கள்"],
  "history.balance": ["Balance", "Balance", "बैलेंस", "இருப்பு"],

  // ---- reminder
  "reminder.title": ["WhatsApp reminder", "WhatsApp reminder", "WhatsApp रिमाइंडर", "WhatsApp நினைவூட்டல்"],
  "reminder.building": ["Bana rahe hain…", "Preparing…", "बना रहे हैं…", "தயாராகிறது…"],
  "reminder.to": ["To +{phone}", "To +{phone}", "+{phone} को", "பெறுநர் +{phone}"],
  "reminder.open": ["WhatsApp kholein", "Open WhatsApp", "WhatsApp खोलें", "WhatsApp திற"],
  "reminder.markSent": ["Mark Sent", "Mark sent", "भेजा हुआ मानें", "அனுப்பியதாகக் குறி"],
  "notice.test": ["Demo preview — test numbers only", "Demo preview — test numbers only", "डेमो प्रीव्यू — सिर्फ़ टेस्ट नंबर", "டெமோ முன்னோட்டம் — சோதனை எண்கள் மட்டும்"],
  "notice.real": ["Demo voice mode, but not every number here is a test number. WhatsApp will message a real person.", "Demo voice mode, but not every number here is a test number. WhatsApp will message a real person.", "डेमो आवाज़ मोड है, पर यहाँ हर नंबर टेस्ट नंबर नहीं है। WhatsApp असली व्यक्ति को संदेश भेजेगा।", "டெமோ குரல் முறைதான், ஆனால் இங்குள்ள எல்லா எண்களும் சோதனை எண்கள் அல்ல. WhatsApp உண்மையான நபருக்குச் செய்தி அனுப்பும்."],

  // ---- offers
  "offers.title": ["Offers & Festival Broadcast", "Offers & Festival Broadcast", "ऑफ़र और त्योहार संदेश", "சலுகைகள் & பண்டிகைச் செய்தி"],
  "offers.festival": ["Festival Offer", "Festival Offer", "त्योहार ऑफ़र", "பண்டிகைச் சலுகை"],
  "offers.weekend": ["Weekend Discount", "Weekend Discount", "वीकेंड छूट", "வார இறுதித் தள்ளுபடி"],
  "offers.newStock": ["New Stock Arrived", "New Stock Arrived", "नया माल आया", "புதிய சரக்கு"],
  "offers.occasionPlaceholder": ["Tyohaar (jaise Diwali)", "Festival (e.g. Diwali)", "त्योहार (जैसे Diwali)", "பண்டிகை (உதா. Diwali)"],
  "offers.occasion": ["Tyohaar", "Festival", "त्योहार", "பண்டிகை"],
  "offers.itemPlaceholder": ["Item Name (optional)", "Item name (optional)", "सामान का नाम (वैकल्पिक)", "பொருளின் பெயர் (விருப்பம்)"],
  "offers.itemLabel": ["Item Name", "Item name", "सामान का नाम", "பொருளின் பெயர்"],
  "offers.shopItems": ["Dukaan ke item", "Shop items", "दुकान का सामान", "கடைப் பொருட்கள்"],
  "offers.discountPlaceholder": ["10% ya ₹5 off", "10% or ₹5 off", "10% या ₹5 off", "10% அல்லது ₹5 off"],
  "offers.discountLabel": ["Discount or offer", "Discount or offer", "छूट या ऑफ़र", "தள்ளுபடி அல்லது சலுகை"],
  "offers.build": ["Links banayein", "Create links", "लिंक बनाएँ", "இணைப்புகள் உருவாக்கு"],
  "offers.noRecipients": ["Phone number wale customers abhi nahi hain.", "No customers with phone numbers yet.", "फ़ोन नंबर वाले ग्राहक अभी नहीं हैं।", "ஃபோன் எண் உள்ள வாடிக்கையாளர் இன்னும் இல்லை."],
  "offers.count": ["{n} customers", "Customers: {n}", "{n} ग्राहक", "வாடிக்கையாளர்: {n}"],
  "offers.skipped": [" · {n} bina phone", " · {n} without a phone", " · {n} बिना फ़ोन", " · ஃபோன் இல்லாதவர் {n}"],
  "offers.sendEach": [" · har ek ko alag Send karein", " · send to each one separately", " · हर एक को अलग भेजें", " · ஒவ்வொருவருக்கும் தனியாக அனுப்புங்கள்"],
  "offers.opened": [" · WhatsApp khola", " · WhatsApp opened", " · WhatsApp खोला", " · WhatsApp திறக்கப்பட்டது"],
  "offers.selectAll": ["Sabko chunein", "Select all", "सभी चुनें", "அனைத்தையும் தேர்வு செய்"],
  "offers.selected": ["{n}/{total} chune", "{n} of {total} selected", "{total} में से {n} चुने", "{total}-இல் {n} தேர்வு"],
  "offers.pick": ["{name} ko chunein", "Select {name}", "{name} को चुनें", "{name} தேர்வு"],
  "offers.sendNext": ["Agla bhejein: {name} ({i}/{n})", "Send next: {name} ({i}/{n})", "अगला भेजें: {name} ({i}/{n})", "அடுத்து அனுப்பு: {name} ({i}/{n})"],
  "offers.allSent": ["Chune hue sabko bhej diya", "Sent to everyone selected", "चुने हुए सभी को भेज दिया", "தேர்ந்தெடுத்த அனைவருக்கும் அனுப்பப்பட்டது"],
  "offers.selectSome": ["Pehle customers chunein", "Select customers first", "पहले ग्राहक चुनें", "முதலில் வாடிக்கையாளர்களைத் தேர்வு செய்யுங்கள்"],
  "offers.send": ["Send on WhatsApp", "Send on WhatsApp", "WhatsApp पर भेजें", "WhatsApp-இல் அனுப்பு"],

  // ---- item rates and stock
  "rates.title": ["Item Rates", "Item Rates", "सामान के रेट", "பொருள் விலைகள்"],
  "rates.subtitle": ["& stock (optional)", "& stock (optional)", "और स्टॉक (वैकल्पिक)", "& இருப்பு (விருப்பம்)"],
  "rates.lowCount": ["{n} low stock", "{n} low stock", "{n} का स्टॉक कम", "{n} இருப்பு குறைவு"],
  "rates.rate": ["Rate ₹", "Rate ₹", "रेट ₹", "விலை ₹"],
  "rates.cost": ["Cost ₹", "Cost ₹", "लागत ₹", "அடக்கம் ₹"],
  "rates.track": ["Track Stock", "Track stock", "स्टॉक ट्रैक करें", "இருப்பைக் கண்காணி"],
  "rates.trackLabel": ["Track Stock: {name}", "Track stock: {name}", "स्टॉक ट्रैक करें: {name}", "இருப்பைக் கண்காணி: {name}"],
  "rates.stock": ["Stock: {amount}", "Stock: {amount}", "स्टॉक: {amount}", "இருப்பு: {amount}"],
  "rates.low": ["Low Stock", "Low stock", "स्टॉक कम", "இருப்பு குறைவு"],
  "rates.addLabel": ["Add stock: {name}", "Add stock: {name}", "स्टॉक जोड़ें: {name}", "இருப்பு சேர்: {name}"],
  "rates.addPlaceholder": ["Naya maal ({unit})", "New stock ({unit})", "नया माल ({unit})", "புதிய சரக்கு ({unit})"],
  "rates.addButton": ["+ Stock", "+ Stock", "+ स्टॉक", "+ இருப்பு"],

  // ---- analytics
  "analytics.subtitle": ["Dukaan ka hisaab", "Shop performance", "दुकान का हिसाब", "கடையின் கணக்கு"],
  "analytics.periodLabel": ["Samay", "Period", "समय", "காலம்"],
  "analytics.today": ["Aaj", "Today", "आज", "இன்று"],
  "analytics.week": ["7 din", "7 days", "7 दिन", "7 நாள்"],
  "analytics.month": ["30 din", "30 days", "30 दिन", "30 நாள்"],
  "analytics.totalSales": ["Total Sales · {period}", "Total Sales · {period}", "कुल बिक्री · {period}", "மொத்த விற்பனை · {period}"],
  "analytics.totalSalesHint": ["Cash + udhaar bikri", "Cash + credit sales", "नकद + उधार बिक्री", "ரொக்கம் + கடன் விற்பனை"],
  // Hinglish and English show the server's own margin label and note.
  "analytics.marginLabel": [null, null, "बिक्री पर मार्जिन", "விற்பனை மார்ஜின்"],
  "analytics.marginNote": [null, null, "जिन सामान की लागत सेव है, उनकी नकद और उधार बिक्री। उधार का पैसा अभी मिला नहीं है, इसलिए यह नकद मुनाफ़ा नहीं है।", "அடக்கவிலை சேமிக்கப்பட்ட பொருட்களின் ரொக்க மற்றும் கடன் விற்பனை. கடன் தொகை இன்னும் வரவில்லை, எனவே இது ரொக்க லாபம் அல்ல."],
  "analytics.marginTitle": ["{label} · {n} din", "{label} · {n} days", "{label} · {n} दिन", "{label} · {n} நாள்"],
  "analytics.marginOn": ["{amount} bikri par", "on {amount} sales", "{amount} की बिक्री पर", "{amount} விற்பனையில்"],
  "analytics.dueNow": ["Kul baaki · abhi", "Outstanding · now", "कुल बाकी · अभी", "நிலுவை · இப்போது"],
  "analytics.customersN": ["{n} customers", "Customers: {n}", "{n} ग्राहक", "வாடிக்கையாளர்: {n}"],
  "analytics.advanceNow": ["Advance jama · abhi", "Advances held · now", "एडवांस जमा · अभी", "முன்பணம் · இப்போது"],
  "analytics.activeN": ["{n} active", "{n} active", "{n} सक्रिय", "செயலில் {n}"],
  "analytics.flowTitle": ["Bikri & Vasooli · {period}", "Sales & Recovery · {period}", "बिक्री और वसूली · {period}", "விற்பனை & வசூல் · {period}"],
  "analytics.cashSales": ["Cash bikri", "Cash sales", "नकद बिक्री", "ரொக்க விற்பனை"],
  "analytics.creditGiven": ["Udhaar diya (Credit)", "Credit given", "उधार दिया", "கொடுத்த கடன்"],
  "analytics.recovery": ["Vasooli (Recovery)", "Recovery", "वसूली", "வசூல்"],
  "analytics.recoveryRatio": ["Recovery ratio {n}%", "Recovery ratio {n}%", "वसूली अनुपात {n}%", "வசூல் விகிதம் {n}%"],
  "analytics.noCredit": ["Is samay mein koi udhaar nahi", "No credit given in this period", "इस समय में कोई उधार नहीं", "இந்தக் காலத்தில் கடன் இல்லை"],
  "analytics.overdue": ["Purana udhaar (Overdue)", "Overdue credit", "पुराना उधार", "பழைய நிலுவை"],
  "analytics.topItems": ["Top-selling hero items", "Top-selling items", "सबसे ज़्यादा बिकने वाला सामान", "அதிகம் விற்கும் பொருட்கள்"],
  "analytics.noItems": ["Abhi item-wise bikri nahi", "No item sales yet", "अभी सामान-वार बिक्री नहीं", "பொருள் வாரியான விற்பனை இன்னும் இல்லை"],
  "analytics.topOverdue": ["Top 5 overdue customers", "Top 5 overdue customers", "सबसे पुराने बाकी वाले 5 ग्राहक", "அதிக பழைய நிலுவை — 5 பேர்"],
  "analytics.noOverdue": ["Koi overdue nahi 🎉", "Nothing overdue 🎉", "कोई पुराना बाकी नहीं 🎉", "பழைய நிலுவை எதுவும் இல்லை 🎉"],

  // ---- settings
  "settings.profile": ["Dukaan Profile", "Shop Profile", "दुकान प्रोफ़ाइल", "கடை விவரம்"],
  "settings.shopName": ["Dukaan ka naam", "Shop name", "दुकान का नाम", "கடையின் பெயர்"],
  "settings.ownerName": ["Maalik ka naam", "Owner name", "मालिक का नाम", "உரிமையாளர் பெயர்"],
  "settings.saveName": ["Naam save karein", "Save names", "नाम सेव करें", "பெயரைச் சேமி"],
  "settings.voiceStatus": ["Voice", "Voice", "आवाज़", "குரல்"],
  "settings.sarvamLive": ["Sarvam live", "Sarvam live", "Sarvam लाइव", "Sarvam நேரடி"],
  "settings.languageCard": ["Voice & Language", "Voice & Language", "आवाज़ और भाषा", "குரல் & மொழி"],
  "settings.displayTitle": ["Display Language (Screen Text)", "Display Language (Screen Text)", "स्क्रीन की भाषा", "திரை மொழி"],
  "settings.displayHint": ["Sirf screen ka text badalta hai. Awaaz ki setting wahi rehti hai.", "Changes screen text only. Your voice settings stay the same.", "सिर्फ़ स्क्रीन का टेक्स्ट बदलता है। आवाज़ की सेटिंग वही रहती है।", "திரையில் உள்ள எழுத்து மட்டுமே மாறும். குரல் அமைப்பு மாறாது."],
  "settings.voiceTitle": ["Voice Language & Speaker (Bolne ki Awaaz)", "Voice Language & Speaker", "बोलने की भाषा और आवाज़", "பேசும் மொழி & குரல்"],
  "settings.voiceLanguage": ["Bolne ki bhasha", "Spoken language", "बोलने की भाषा", "பேசும் மொழி"],
  "settings.autoOption": ["Auto (jaisa aap bolein)", "Auto (matches how you speak)", "ऑटो (जैसा आप बोलें)", "தானாக (நீங்கள் பேசுவது போல)"],
  "settings.speaker": ["Awaaz", "Speaker voice", "आवाज़", "குரல்"],
  "gender.female": ["Female", "Female", "महिला", "பெண்"],
  "gender.male": ["Male", "Male", "पुरुष", "ஆண்"],
  "voiceLang.auto": ["Auto", "Auto", "ऑटो", "தானாக"],
  "voiceLang.en-IN": ["English", "English", "अंग्रेज़ी", "ஆங்கிலம்"],
  "voiceLang.hi-IN": ["Hindi", "Hindi", "हिन्दी", "இந்தி"],
  "voiceLang.ta-IN": ["Tamil", "Tamil", "तमिल", "தமிழ்"],
  "settings.voiceNote": ["Demo mode (MOCK_MODE=true) mein awaaz neural ya aapke phone/browser ki Indian voices se aati hai. Tamil jawab abhi English mein bole jaate hain.", "Demo mode (MOCK_MODE=true) uses neural voices or your device's Indian voices. Tamil replies are currently spoken in English.", "डेमो मोड (MOCK_MODE=true) में neural आवाज़ या आपके फ़ोन/ब्राउज़र की भारतीय आवाज़ें इस्तेमाल होती हैं। तमिल जवाब अभी अंग्रेज़ी में बोले जाते हैं।", "டெமோ முறையில் (MOCK_MODE=true) neural குரல் அல்லது உங்கள் ஃபோன்/உலாவியின் இந்தியக் குரல்கள் பயன்படுகின்றன. தமிழ் பதில்கள் தற்போது ஆங்கிலத்தில் பேசப்படுகின்றன."],
  "settings.upiCard": ["UPI & Security", "UPI & Security", "UPI और सुरक्षा", "UPI & பாதுகாப்பு"],
  "settings.upiPlaceholder": ["dukaan@upi", "shop@upi", "dukaan@upi", "kadai@upi"],
  "settings.upiId": ["UPI ID", "UPI ID", "UPI ID", "UPI ID"],
  "settings.qrAlt": ["UPI QR for {upi}", "UPI QR for {upi}", "{upi} का UPI QR", "{upi} UPI QR"],
  "settings.qrCaption": ["{upi} · scan karke payment", "{upi} · scan to pay", "{upi} · स्कैन करके भुगतान", "{upi} · ஸ்கேன் செய்து செலுத்துங்கள்"],
  "settings.shopPin": ["Shop PIN", "Shop PIN", "दुकान PIN", "கடை PIN"],
  "settings.pinHidden": ["PIN chhupa hua hai", "PIN is hidden", "PIN छिपा हुआ है", "PIN மறைக்கப்பட்டுள்ளது"],
  "settings.changePin": ["PIN badlein", "Change PIN", "PIN बदलें", "PIN மாற்று"],
  "settings.pinNote": ["Export, dukaan ka naam ya UPI badalna aur customer hatana PIN ke bina nahi hoga.", "Export, changing the shop name or UPI, and removing a customer all need the PIN.", "एक्सपोर्ट, दुकान का नाम या UPI बदलना और ग्राहक हटाना PIN के बिना नहीं होगा।", "ஏற்றுமதி, கடைப் பெயர் அல்லது UPI மாற்றம், வாடிக்கையாளரை நீக்குதல் ஆகியவற்றுக்கு PIN அவசியம்."],
  "settings.dataCard": ["Data & Reset", "Data & Reset", "डेटा और रीसेट", "தரவு & மீட்டமைப்பு"],
  "settings.backup": ["Backup", "Backup", "बैकअप", "காப்புப்பிரதி"],
  "settings.csv": ["CSV backup download", "Download CSV backup", "CSV बैकअप डाउनलोड", "CSV காப்புப்பிரதி பதிவிறக்கு"],
  "settings.removeCustomer": ["Customer hatayein", "Remove a customer", "ग्राहक हटाएँ", "வாடிக்கையாளரை நீக்கு"],
  "settings.removeNote": ["Naam aur phone mita diye jaate hain; ledger history surakshit rehti hai.", "Name and phone are erased; ledger history is kept.", "नाम और फ़ोन मिटा दिए जाते हैं; खाते का इतिहास सुरक्षित रहता है।", "பெயரும் ஃபோன் எண்ணும் அழிக்கப்படும்; கணக்கு வரலாறு பாதுகாக்கப்படும்."],
  "settings.chooseCustomer": ["Customer chuniye", "Choose a customer", "ग्राहक चुनिए", "வாடிக்கையாளரைத் தேர்ந்தெடுங்கள்"],
  "settings.chooseCustomerOption": ["Customer chuniye…", "Choose a customer…", "ग्राहक चुनिए…", "வாடிக்கையாளரைத் தேர்ந்தெடுங்கள்…"],
  "settings.balanceDue": ["{name} ka balance {amount} abhi baaki hai.", "{name} still has a balance of {amount}.", "{name} का बैलेंस {amount} अभी बाकी है।", "{name} கணக்கில் {amount} இருப்பு இன்னும் உள்ளது."],
  "settings.ackBalance": ["Haan, baaki ke saath anonymize karein", "Yes, anonymize with this balance", "हाँ, बाकी के साथ नाम-पहचान हटाएँ", "ஆம், இருப்புடன் அடையாளத்தை நீக்கு"],
  "settings.anonymize": ["Anonymize customer", "Anonymize customer", "ग्राहक की पहचान हटाएँ", "வாடிக்கையாளர் அடையாளத்தை நீக்கு"],
  "settings.newShop": ["Nayi dukaan shuru karein", "Start a new shop", "नई दुकान शुरू करें", "புதிய கடையைத் தொடங்கு"],
  "settings.newShopNote": ["Demo data hata kar khaali khata. Yeh wapas nahi ho sakta.", "Removes demo data and leaves an empty ledger. This cannot be undone.", "डेमो डेटा हटाकर खाली खाता। यह वापस नहीं हो सकता।", "டெமோ தரவை அழித்து காலியான கணக்கு. இதைத் திரும்பப் பெற முடியாது."],
  "settings.reset": ["Fresh Shop Reset", "Fresh Shop Reset", "दुकान नए सिरे से रीसेट", "கடையைப் புதிதாக மீட்டமை"],
  "reset.title": ["Sab kuch mitayein?", "Erase everything?", "सब कुछ मिटाएँ?", "அனைத்தையும் அழிக்கவா?"],
  "reset.warning": ["Saare customers, poora ledger aur sales ka hisaab hamesha ke liye mit jayega. Stock tracking aur UPI ID bhi hat jayenge.", "All customers, the whole ledger and sales figures will be erased permanently. Stock tracking and the UPI ID are removed too.", "सारे ग्राहक, पूरा खाता और बिक्री का हिसाब हमेशा के लिए मिट जाएगा। स्टॉक ट्रैकिंग और UPI ID भी हट जाएँगे।", "எல்லா வாடிக்கையாளர்களும், முழுக் கணக்கும், விற்பனை விவரங்களும் நிரந்தரமாக அழியும். இருப்புக் கண்காணிப்பும் UPI ID-யும் நீக்கப்படும்."],
  "reset.kept": ["Item, rate, dukaan ka naam (baad mein badal sakte hain) aur PIN rahenge. Zaroorat ho to pehle CSV backup lijiye.", "Items, rates, the shop name (you can change it later) and the PIN are kept. Take a CSV backup first if you need one.", "सामान, रेट, दुकान का नाम (बाद में बदल सकते हैं) और PIN रहेंगे। ज़रूरत हो तो पहले CSV बैकअप लीजिए।", "பொருட்கள், விலைகள், கடைப் பெயர் (பிறகு மாற்றலாம்), PIN ஆகியவை இருக்கும். தேவையானால் முதலில் CSV காப்புப்பிரதி எடுங்கள்."],
  "reset.backupFirst": ["Pehle CSV backup", "CSV backup first", "पहले CSV बैकअप", "முதலில் CSV காப்புப்பிரதி"],
  "reset.confirm": ["Haan, sab mitayein", "Yes, erase everything", "हाँ, सब मिटाएँ", "ஆம், அனைத்தையும் அழி"],

  // ---- PIN
  "pin.title": ["Shop PIN", "Shop PIN", "दुकान PIN", "கடை PIN"],
  "pin.inputLabel": ["4 digit PIN", "4-digit PIN", "4 अंकों का PIN", "4 இலக்க PIN"],
  "pin.checking": ["Check ho raha hai…", "Checking…", "जाँच हो रही है…", "சரிபார்க்கிறது…"],
  "pin.unlock": ["Unlock", "Unlock", "अनलॉक", "திற"],
  "pin.newTitle": ["Naya PIN", "New PIN", "नया PIN", "புதிய PIN"],
  "pin.newLabel": ["Naya 4-ank PIN", "New 4-digit PIN", "नया 4 अंकों का PIN", "புதிய 4 இலக்க PIN"],
  "pin.again": ["Dobara daaliye", "Enter it again", "दोबारा डालिए", "மீண்டும் உள்ளிடுங்கள்"],
  "pin.savePin": ["Save PIN", "Save PIN", "PIN सेव करें", "PIN சேமி"],
  "pinReason.csv": ["CSV backup ke liye PIN daaliye", "Enter your PIN for the CSV backup", "CSV बैकअप के लिए PIN डालिए", "CSV காப்புப்பிரதிக்கு PIN உள்ளிடுங்கள்"],
  "pinReason.upi": ["UPI ID badalne ke liye PIN daaliye", "Enter your PIN to change the UPI ID", "UPI ID बदलने के लिए PIN डालिए", "UPI ID மாற்ற PIN உள்ளிடுங்கள்"],
  "pinReason.profile": ["Dukaan ka naam badalne ke liye PIN daaliye", "Enter your PIN to change the shop name", "दुकान का नाम बदलने के लिए PIN डालिए", "கடைப் பெயரை மாற்ற PIN உள்ளிடுங்கள்"],
  "pinReason.pin": ["PIN badalne ke liye purana PIN daaliye", "Enter your current PIN to change it", "PIN बदलने के लिए पुराना PIN डालिए", "PIN மாற்ற பழைய PIN உள்ளிடுங்கள்"],
  "pinReason.reset": ["Dukaan ka poora data mitane ke liye PIN daaliye", "Enter your PIN to erase all shop data", "दुकान का पूरा डेटा मिटाने के लिए PIN डालिए", "கடையின் முழுத் தரவையும் அழிக்க PIN உள்ளிடுங்கள்"],
  "pinReason.remove": ["Customer hatane ke liye PIN daaliye", "Enter your PIN to remove a customer", "ग्राहक हटाने के लिए PIN डालिए", "வாடிக்கையாளரை நீக்க PIN உள்ளிடுங்கள்"],
};

/** `translate("hi", "demo.count", { n: 13 })`. Returns null where a screen should use server text. */
export function translate(lang, key, values) {
  const row = STRINGS[key];
  if (!row) return key;
  const text = row[COLUMN[lang] ?? 0];
  if (text === null || !values) return text;
  return text.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
}
