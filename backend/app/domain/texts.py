"""What we tell callers, in their language. Fixed texts: no model, and nothing private.

No text promises that money comes back (the banks decide that), and none holds a name, an account number or a balance.
NOT_OWNER and REPORT_RECEIVED say only what City Notice 2 allows: that we got the report, and what to do next.
"""

from numbers import Number

LANGUAGES = ("bn", "banglish", "en")

# kind: (Bangla, Banglish, English). {frozen}, {loss} and {amount} are amounts of money.
TEXTS = {
    "RECOVERED": (
        "আপনার অভিযোগ আমরা যাচাই করেছি। যে {frozen} টাকা আপনার কাছ থেকে নেওয়া হয়েছে, তা এখন আটকানো আছে, কেউ তুলতে পারবে না। এরপর কী হবে তা ব্যাংক ঠিক করবে এবং আপনাকে জানাবে। PIN বা কোড কাউকে দেবেন না।",
        "Apnar report amra check korechi. Je {frozen} taka apnar kach theke neya hoyeche, ta ekhon atkano ache, keu tulte parbe na. Er por ki hobe ta bank thik korbe ebong apnake janabe. PIN ba code kauke diben na.",
        "We have checked your report. The {frozen} Tk that was taken from you is now frozen, so nobody can take it out. The bank will decide what happens next and will tell you. Never share your PIN or a code with anyone.",
    ),
    "PARTIAL": (
        "আপনার অভিযোগ আমরা যাচাই করেছি। {loss} টাকার মধ্যে {frozen} টাকা আমরা আটকাতে পেরেছি। বাকি টাকা আমরা পৌঁছানোর আগেই সরিয়ে নেওয়া হয়েছে। এরপর কী হবে তা ব্যাংক ঠিক করবে। থানায় একটি GD করুন এবং সব SMS রেখে দিন।",
        "Apnar report amra check korechi. {loss} takar moddhe {frozen} taka amra atkate perechi. Baki taka amra dhorar agei shoriye neya hoyeche. Er por ki hobe ta bank thik korbe. Thanay ekta GD korun ebong shob SMS rekhe din.",
        "We have checked your report. We could freeze {frozen} Tk of the {loss} Tk. The rest was moved away before we could reach it. The bank will decide what happens next. Please file a report (GD) with the police and keep all your messages.",
    ),
    "LOST": (
        "আপনার অভিযোগ আমরা যাচাই করেছি এবং টাকাটা কোথায় গেছে খুঁজে দেখেছি। দুঃখিত, আমরা পৌঁছানোর আগেই টাকা তুলে নেওয়া হয়েছে, তাই আটকানো যায়নি। থানায় একটি GD করুন, সব SMS রেখে দিন এবং আপনার ব্যাংকে যোগাযোগ করুন।",
        "Apnar report amra check korechi ebong taka kothay geche khuje dekhechi. Dukkhito, amra dhorar agei taka tule neya hoyeche, tai atkano jay ni. Thanay ekta GD korun, shob SMS rekhe din ebong apnar bank e jogajog korun.",
        "We have checked your report and followed the money. We are sorry: it was taken out before we could reach it, so we could not freeze it. Please file a report (GD) with the police, keep all your messages and contact your bank.",
    ),
    "NOT_THEFT": (
        "এই লেনদেনের রেকর্ড আমরা দেখেছি। রেকর্ডে চুরির প্রমাণ পাওয়া যায়নি, তাই আমরা কোনো টাকা আটকাইনি। আপনার কাছে নতুন কোনো তথ্য থাকলে, যেমন কেউ ফোন করেছিল বা কোড চেয়েছিল, আমাদের আবার লিখুন।",
        "Ei payment er record amra dekhechi. Record e churir proman paoya jay ni, tai amra kono taka atkai ni. Apnar kache notun kono tothyo thakle, jemon keu phone korechilo ba code cheyechilo, amader abar likhun.",
        "We have looked at the records of this payment. They do not show a theft, so we have not frozen any money. If you know anything more, for example that someone called you or asked for a code, please write to us again.",
    ),
    "DISPUTE": (
        "আপনার অসুবিধার জন্য দুঃখিত। এটি বিক্রেতার সঙ্গে কেনাকাটার বিষয়, চুরি নয়, তাই আমরা বিক্রেতার টাকা আটকাতে পারি না। আগে বিক্রেতার সঙ্গে কথা বলুন এবং রসিদ রেখে দিন। সমাধান না হলে আপনার ব্যাংকে অভিযোগ করতে পারেন। বিক্রেতা ভুয়া মনে হলে আমাদের সঙ্গে সঙ্গে জানান।",
        "Apnar oshubidhar jonno dukkhito. Eta bikretar shathe kenakatar bishoy, churi na, tai amra bikretar taka atkate pari na. Age bikretar shathe kotha bolun ebong receipt rekhe din. Shomadhan na hole apnar bank e obhijog korte paren. Bikreta bhua mone hole amader shathe shathe janan.",
        "We are sorry for the trouble. This is a matter between you and the seller, not a theft, so we cannot freeze the seller's money. Please talk to the seller first and keep your receipt. If that does not help, you can complain to your bank. If you find out that the seller was never real, tell us at once.",
    ),
    "NOT_FOUND": (
        "আপনি যে লেনদেনের কথা বলেছেন, রেকর্ডে তা আমরা খুঁজে পাইনি। SMS দেখে লেনদেন নম্বর, টাকার পরিমাণ ও সময় আমাদের লিখে পাঠান, আমরা আবার দেখব।",
        "Apni je payment er kotha bolechen, record e ta amra khuje pai ni. SMS dekhe transaction number, takar poriman ar shomoy amader likhe pathan, amra abar dekhbo.",
        "We could not find the payment you wrote about in the records. Please send us the transaction number from your SMS, the amount and the time, and we will look again.",
    ),
    "RELEASED": (
        "আমরা যাচাই করেছি। আপনার {amount} টাকার ওপর থেকে ফ্রিজ তুলে নেওয়া হয়েছে, এখন ব্যবহার করতে পারবেন। অসুবিধার জন্য আমরা দুঃখিত।",
        "Amra check korechi. Apnar {amount} takar upor theke freeze tule neya hoyeche, ekhon use korte parben. Oshubidhar jonno amra dukkhito.",
        "We have checked. The freeze on your {amount} Tk has been lifted, and you can use the money again. We are sorry for the trouble.",
    ),
    "RELEASE_REFUSED": (
        "আমরা যাচাই করেছি, তবে এখন ফ্রিজ তুলতে পারছি না, কারণ টাকাটা কোথা থেকে এসেছে তা রেকর্ডের সঙ্গে মেলেনি। টাকার উৎসের কাগজ ও NID নিয়ে আপনার ব্যাংকে যোগাযোগ করুন।",
        "Amra check korechi, tobe ekhon freeze tulte parchi na, karon taka kotha theke esheche ta record er shathe mele ni. Takar utsho er kagoj ar NID niye apnar bank e jogajog korun.",
        "We have checked, but we cannot lift the freeze now, because the records do not yet confirm where the money came from. Please contact your bank with your NID and papers that show the source of the money.",
    ),
    "NO_FREEZE": (
        "আপনার অ্যাকাউন্টে জালিয়াতির কারণে কোনো ফ্রিজ আমরা পাইনি। টাকা অন্য কোনো কারণে আটকে থাকতে পারে, যা আমরা খুলতে পারি না। অনুগ্রহ করে NID নিয়ে আপনার ব্যাংকে যোগাযোগ করুন।",
        "Apnar account e fraud er karone kono freeze amra pai ni. Taka onno kono karone atke thakte pare, ja amra khulte pari na. Doya kore NID niye apnar bank e jogajog korun.",
        "We found no fraud freeze on your account. The money may be held for another reason, which we cannot change. Please contact your bank and bring your NID.",
    ),
    "NOT_OWNER": (
        "আপনার বার্তা আমরা পেয়েছি। অ্যাকাউন্টটি আপনার নিজের নয়, তাই এর কোনো তথ্য আমরা জানাতে পারি না, সম্পর্ক যা-ই হোক। অ্যাকাউন্টের মালিককে নিজে আমাদের লিখতে বা তাঁর ব্যাংকে যোগাযোগ করতে বলুন।",
        "Apnar message amra peyechi. Account ta apnar nijer na, tai er kono tothyo amra janate pari na, shomporko jai hok. Account er malik ke nije amader likhte ba tar bank e jogajog korte bolun.",
        "We have received your message. This is not your own account, so we cannot tell you anything about it, whatever your relationship. Please ask the owner to write to us or to contact their bank.",
    ),
    "REPORT_RECEIVED": (
        "ধন্যবাদ, আপনার রিপোর্ট আমরা পেয়েছি। অ্যাকাউন্টটি আপনার নিজের নয়, তাই এর বেশি কিছু জানাতে পারি না। অ্যাকাউন্টের মালিককে নিজে আমাদের লিখতে বলুন, এবং PIN বা কোড কাউকে না দিতে বলুন।",
        "Dhonnobad, apnar report amra peyechi. Account ta apnar nijer na, tai er beshi kichu janate pari na. Account er malik ke nije amader likhte bolun, ebong PIN ba code kauke na dite bolun.",
        "Thank you, we have received your report. As this is not your own account, we cannot tell you more. Please ask the owner to write to us too, and not to share a PIN or code with anyone.",
    ),
    "COURT": (
        "আদালতের আদেশে টাকা আটকানো বা ছাড়া আমাদের এখতিয়ারে নেই। যে ব্যাংকে অ্যাকাউন্ট, আদালতকে সেই ব্যাংকের আইন শাখায় আদেশটি পাঠাতে হবে। ছবি বা কপি যথেষ্ট নয়।",
        "Court er order e taka atkano ba chhara amader hate nei. Je bank e account, court ke shei bank er legal office e order ta pathate hobe. Chobi ba copy jothesto na.",
        "We cannot place, change or lift a hold for a court. The court must send its order to the legal office of the bank that holds the account. A photo or a copy is not enough.",
    ),
    "BLOCKED": (
        "এটি জালিয়াতির কারণে করা ফ্রিজ নয়, তাই আমরা এটি খুলতে পারি না। বন্ধ কার্ড বা অচল অ্যাকাউন্টের বিষয়ে আপনার ব্যাংকই সাহায্য করতে পারে। NID নিয়ে ব্যাংকে যোগাযোগ করুন।",
        "Eta fraud er karone kora freeze na, tai amra eta khulte pari na. Bondho card ba ochol account er bepare apnar bank e shahajjo korte pare. NID niye bank e jogajog korun.",
        "This is not a fraud freeze, so we cannot lift it. Your bank can help with a blocked card or an account that is not in use. Please contact your bank and bring your NID.",
    ),
    "UNFINISHED": (
        "আপনার বার্তা ও আমরা যা পেয়েছি সব সংরক্ষিত আছে, তবে আজ রাতে যাচাই শেষ করা যায়নি। সব SMS ও লেনদেন নম্বর রেখে দিন এবং আপনার ব্যাংকে যোগাযোগ করুন। PIN বা কোড কাউকে দেবেন না।",
        "Apnar message ar amra ja peyechi shob rakha ache, tobe aj rate check shesh kora jay ni. Shob SMS ar transaction number rekhe din ebong apnar bank e jogajog korun. PIN ba code kauke diben na.",
        "Your message and everything we found are saved, but we could not finish checking tonight. Please keep your messages and the transaction number, and contact your bank. Never share your PIN or a code with anyone.",
    ),
    # Replies to messages that need no case.
    "BALANCE": (
        "আপনার অ্যাকাউন্টে এখন {amount} টাকা আছে। PIN বা কোড কাউকে দেবেন না, ব্যাংকের লোক বললেও না।",
        "Apnar account e ekhon {amount} taka ache. PIN ba code kauke diben na, bank er lok bolleo na.",
        "Your account holds {amount} Tk right now. Never share your PIN or a code with anyone, not even with bank staff.",
    ),
    "SPAM": (
        "আপনার বার্তার জন্য ধন্যবাদ। অ্যাকাউন্ট নিয়ে কোনো সাহায্য লাগলে যেকোনো সময় লিখুন। ভালো থাকবেন।",
        "Apnar message er jonno dhonnobad. Account niye kono help lagle jekono shomoy likhun. Bhalo thakben.",
        "Thank you for your message. If you need help with your account, write to us at any time. Take care.",
    ),
    "ASK_BANK": (
        "দুঃখিত, এই প্রশ্নের নিশ্চিত উত্তর এখন আমাদের কাছে নেই। অনুগ্রহ করে আপনার ব্যাংকের শাখায় বা হেল্পলাইনে জেনে নিন।",
        "Dukkhito, ei proshner nishchit uttor ekhon amader kache nei. Doya kore apnar bank er branch e ba helpline e jene nin.",
        "Sorry, we do not have a certain answer to this right now. Please ask at a branch of your bank or on its helpline.",
    ),
}
# The same text without the figure, for when it isn't known.
WITHOUT_FIGURES = {
    "RECOVERED": (("যে {frozen} টাকা", "Je {frozen} taka", "The {frozen} Tk"), ("যে টাকা", "Je taka", "The money")),
    "PARTIAL": (
        ("{loss} টাকার মধ্যে {frozen} টাকা", "{loss} takar moddhe {frozen} taka", "{frozen} Tk of the {loss} Tk"),
        ("টাকার একটি অংশ", "Takar ekta ongsho", "part of the money"),
    ),
    "RELEASED": (("{amount} টাকার", "{amount} takar", "your {amount} Tk"), ("টাকার", "takar", "your money")),
    "BALANCE": (
        ("এখন {amount} টাকা আছে", "ekhon {amount} taka ache", "Your account holds {amount} Tk right now"),
        ("কত টাকা আছে, তা ব্যাংকের অ্যাপে দেখুন", "koto taka ache, ta bank er app e dekhun", "You can see your balance in your bank's app"),
    ),
}


def taka(amount: int, language: str) -> str:
    """1,30,000 in Bangla and Banglish, 130,000 in English."""
    if language == "en" or amount < 100_000:
        return f"{amount:,}"
    head, tail = divmod(amount, 1000)
    parts = [f"{tail:03}"]
    while head:
        head, pair = divmod(head, 100)
        parts.append(f"{pair:02}" if head else str(pair))
    return ",".join(reversed(parts))


def caller_message(kind: str, language: str, **facts) -> str:
    """`kind`: a key of TEXTS. `facts`: frozen, loss, amount (whole Taka). Never raises, so that every caller gets a reply."""
    if kind not in TEXTS:
        kind = "UNFINISHED"
    column = LANGUAGES.index(language) if language in LANGUAGES else 2
    text = TEXTS[kind][column]
    figures = {name: taka(int(value), language) for name, value in facts.items() if isinstance(value, Number) and (value > 0 or kind == "BALANCE")}
    try:
        return text.format(**figures)
    except KeyError:
        known, unknown = WITHOUT_FIGURES[kind]
        return text.replace(known[column], unknown[column])
