"""Hand-written text fragments for the offline (template) text renderer.

Text only. Nothing here influences labels. Cue phrases (outage, channel switch, repeated
explanation) are matched by ces_agent/dataset/cues.py, so wording changes there and here must
stay in sync; the generator verifies every ticket.
"""

# Per-issue text. {shop} is substituted.
ISSUE_TEXT: dict[str, dict[str, list[str]]] = {
    # ------------------------------------------------------------------ billing
    "double_charge": {
        "subject": ["Charged twice for this month's subscription", "Double debit on our account"],
        "body": [
            "Our bank statement shows the monthly subscription for {shop} was debited twice on the 1st, both for the same amount. Can you refund the duplicate?",
            "We were charged two times for the same invoice this month. Please check and reverse one of the payments.",
        ],
        "body_limited": ["Hello, you take money two times for subscription this month. Same amount. Please give back one."],
        "prior_body": ["We see a double debit for the subscription on our bank account. Could you look into it?"],
        "agent_fix": ["Thanks for flagging this. I've requested a refund of the duplicate charge; it should reach your account within 5 business days."],
        "short": ["the double charge"],
    },
    "payout_missing": {
        "subject": ["Card payouts not received", "Missing payout for last week's sales"],
        "body": [
            "The card payouts for {shop} from last Thursday and Friday never reached our bank account. The dashboard says 'paid' but the money isn't there.",
            "We haven't received the settlement for three days of card sales. We need this money to pay our suppliers.",
        ],
        "body_limited": ["Hi, money from card sales not come to our bank. 3 days missing. Dashboard say paid but bank say nothing."],
        "prior_body": ["Our payout from earlier this week is missing from the bank account. Can you check?"],
        "agent_fix": ["I've checked with our payments team: the payout was delayed by a bank holiday and has now been re-sent."],
        "short": ["the missing payouts"],
    },
    "wrong_vat_invoice": {
        "subject": ["VAT on invoice is wrong", "Invoice shows 21% VAT instead of 6%"],
        "body": [
            "Our latest invoice applies 21% VAT on the terminal rental, but our accountant says it should be listed differently. Can you send a corrected invoice?",
            "The VAT number of {shop} is missing on the invoice, so our accountant can't book it. Please reissue it.",
        ],
        "body_limited": ["Invoice is wrong, VAT number not there. Accountant say he cannot use. Please new invoice."],
        "prior_body": ["Our invoice has the wrong VAT details. Could you correct it?"],
        "agent_fix": ["I've corrected the VAT details on your account and reissued the invoice."],
        "short": ["the invoice VAT problem"],
    },
    "cancel_subscription": {
        "subject": ["How do I cancel the extra kitchen screen subscription?", "Cancel add-on subscription"],
        "body": [
            "We no longer use the kitchen display add-on. How can we cancel it, and from which date will it stop being billed?",
            "Could you tell me how to cancel the loyalty module for {shop}? We don't use it.",
        ],
        "body_limited": ["We want stop the kitchen screen option. How to cancel please?"],
        "prior_body": ["I'd like to cancel an add-on. What are the steps?"],
        "agent_fix": ["You can cancel it under Settings > Subscription. I've also sent you the confirmation link."],
        "short": ["the cancellation"],
    },
    "fee_question": {
        "subject": ["Question about card transaction fees", "What is the fee for Bancontact payments?"],
        "body": [
            "Can you explain how the transaction fees are calculated for Bancontact versus Visa? Our monthly fee overview looks higher than expected.",
            "Quick question: is there a separate fee for contactless payments under 5 euro?",
        ],
        "body_limited": ["Question: how much is fee for Bancontact and for Visa? It look more than before."],
        "prior_body": ["I have a question about the transaction fees on my statement."],
        "agent_fix": ["Here's the fee breakdown for your plan; Bancontact is charged per transaction and Visa as a percentage."],
        "short": ["the fee question"],
    },
    # ----------------------------------------------------------------- hardware
    "terminal_wont_boot": {
        "subject": ["Payment terminal won't turn on", "Terminal stuck on boot screen"],
        "body": [
            "Our payment terminal at {shop} is stuck on the logo screen and won't start. We already unplugged it and restarted it several times.",
            "The card terminal doesn't power on anymore. The light blinks red and nothing else happens.",
        ],
        "body_limited": ["The payment machine not start. Only logo on screen. We restart many times, nothing."],
        "prior_body": ["Our terminal didn't start this morning. It's stuck on the logo."],
        "agent_fix": ["Please hold the power button for 15 seconds to force a reset. That should bring it back. Let us know if it happens again."],
        "short": ["the terminal that won't start"],
    },
    "card_reader_declines": {
        "subject": ["Card reader declines every card", "All card payments failing"],
        "body": [
            "Every card payment on our terminal fails with 'transaction declined', even with cards that work elsewhere. Cash is the only thing working at {shop}.",
            "Our card reader declines all contactless and chip payments since this morning.",
        ],
        "body_limited": ["All cards say declined on the machine. Also cards from my family. Only cash work."],
        "prior_body": ["The card reader keeps declining payments. Can you check our account?"],
        "agent_fix": ["We've refreshed the terminal's payment keys remotely. Please try a test payment."],
        "short": ["the declined card payments"],
    },
    "printer_offline": {
        "subject": ["Receipt printer shows offline", "Kitchen printer not printing orders"],
        "body": [
            "The receipt printer at {shop} shows 'offline' in the app even though it's switched on and has paper.",
            "Our kitchen printer stopped printing orders. The app says the printer can't be reached.",
        ],
        "body_limited": ["Printer for tickets say offline. It is on and has paper. No print."],
        "prior_body": ["Our receipt printer went offline. Can you help reconnect it?"],
        "agent_fix": ["Please re-pair the printer under Settings > Devices. I've sent the steps by email."],
        "short": ["the printer problem"],
    },
    "cash_drawer_stuck": {
        "subject": ["Cash drawer doesn't open", "Cash drawer not opening after sale"],
        "body": [
            "The cash drawer doesn't open automatically after a cash sale anymore. We have to open it with the key every time.",
            "Our cash drawer stays locked when we close a cash sale at {shop}.",
        ],
        "body_limited": ["Cash drawer not open after sale. We use the key every time."],
        "prior_body": ["The cash drawer stopped opening after sales."],
        "agent_fix": ["Please check the drawer cable is connected to the printer port; I've also reset the drawer setting on our side."],
        "short": ["the cash drawer"],
    },
    "replacement_delivery": {
        "subject": ["Where is our replacement terminal?", "Replacement device delivery"],
        "body": [
            "We were promised a replacement terminal for our broken one. Can you tell us when it will be delivered to {shop}?",
            "Is there a tracking number for the replacement printer you are sending us?",
        ],
        "body_limited": ["You say you send new machine. When it come? We have no tracking."],
        "prior_body": ["Can you confirm the replacement device has been shipped?"],
        "agent_fix": ["The replacement has been shipped; here's the tracking link."],
        "short": ["the replacement delivery"],
    },
    # --------------------------------------------------------------- onboarding
    "go_live_blocked": {
        "subject": ["Can't activate the till for go-live", "Account not activated, can't start selling"],
        "body": [
            "We finished the setup for {shop} but the till still says 'account not activated', so we can't ring up any sales.",
            "Our new account is still in test mode and we can't process real orders. The activation step in the setup wizard fails.",
        ],
        "body_limited": ["Setup is finish but system say account not active. We cannot sell anything."],
        "prior_body": ["Our account still isn't activated after setup. What's missing?"],
        "agent_fix": ["I've completed the activation from our side; you should now be able to sell."],
        "short": ["the account activation"],
    },
    "menu_import_fails": {
        "subject": ["Menu import fails with error", "Can't import our product list"],
        "body": [
            "When we upload our product list (CSV) the import stops with 'invalid format at line 1'. We used your template.",
            "We're trying to import the menu of {shop} but only half of the products appear after the import.",
        ],
        "body_limited": ["I upload products file but error 'invalid format'. I use your template."],
        "prior_body": ["The menu import gives an error. Can you check the file?"],
        "agent_fix": ["The file had semicolons instead of commas; I've converted it and imported it for you."],
        "short": ["the menu import"],
    },
    "bank_account_link": {
        "subject": ["Bank account verification pending", "Can't link our bank account"],
        "body": [
            "The bank account verification for {shop} has been 'pending' for a while. Do you need another document from us?",
            "The setup wizard rejects our IBAN when linking the bank account for payouts.",
        ],
        "body_limited": ["Bank account still pending. You need more paper from us?"],
        "prior_body": ["Our bank account verification is still pending."],
        "agent_fix": ["We've received your bank statement and the verification is now complete."],
        "short": ["the bank account verification"],
    },
    "staff_logins": {
        "subject": ["How to add staff logins?", "Setting up staff PIN codes"],
        "body": [
            "How do I create separate logins for our weekend staff, so they can only use the till and not see reports?",
            "Can staff members have their own PIN code at {shop}? I can't find it in the settings.",
        ],
        "body_limited": ["How I make login for my staff? Only for selling, not see reports."],
        "prior_body": ["How do I add a staff member?"],
        "agent_fix": ["You can add staff under Team > Add member and choose the 'Cashier' role."],
        "short": ["the staff logins"],
    },
    # -------------------------------------------------------------------- other
    "online_ordering_sync": {
        "subject": ["Online orders not showing on till", "Webshop orders missing"],
        "body": [
            "Orders from our online ordering page are not appearing on the till at {shop}. Customers come to pick up orders we never saw.",
            "The online ordering page shows products we removed weeks ago. The sync with the till seems broken.",
        ],
        "body_limited": ["Orders from website not come on the till. Customer come and we have nothing ready."],
        "prior_body": ["Our online orders aren't syncing with the till."],
        "agent_fix": ["I've re-connected the online ordering integration; new orders should now sync."],
        "short": ["the online ordering sync"],
    },
    "feature_request": {
        "subject": ["Feature request: split bill by item", "Suggestion: loyalty stamps on receipt"],
        "body": [
            "Would it be possible to split a bill by item between customers? Many of our tables ask for it.",
            "It would be great if the receipt could show the customer's loyalty stamps. Is that planned?",
        ],
        "body_limited": ["Idea: can you make split bill per item? Customers ask a lot."],
        "prior_body": ["I have a suggestion for a new feature."],
        "agent_fix": ["Thanks for the suggestion, I've passed it to our product team."],
        "short": ["my feature request"],
    },
    "data_export": {
        "subject": ["Export of all sales data", "How to export sales history for accountant?"],
        "body": [
            "Our accountant needs a full export of {shop}'s sales for this year. Where can I download it?",
            "Is there a way to export all transactions with VAT split per month?",
        ],
        "body_limited": ["Accountant need all sales of this year. How I download?"],
        "prior_body": ["How can I export my sales data?"],
        "agent_fix": ["You can export it under Reports > Export. I've attached a guide."],
        "short": ["the data export"],
    },
}

# Blocking issues: what "the shop is open and sales are blocked right now" sounds like.
OUTAGE: dict[str, dict[str, list[str]]] = {
    "terminal_wont_boot": {
        "fluent": ["We're open right now and have a queue at the counter - we can't take a single card payment.",
                   "It's the middle of lunch service and customers are waiting at the counter; we're turning card payers away."],
        "limited": ["Shop is open now, customers waiting, we cannot take card payment."],
    },
    "card_reader_declines": {
        "fluent": ["We're open right now and turning customers away because we can only take cash.",
                   "It's the middle of the morning rush and customers are waiting at the till."],
        "limited": ["Shop is open now and customers wait, only cash possible."],
    },
    "go_live_blocked": {
        "fluent": ["Today is our opening day and we're open right now, but we can't ring up a single order.",
                   "We opened the doors this morning and customers are waiting while we write orders on paper."],
        "limited": ["Today is opening day, shop is open now, customers wait and we cannot sell."],
    },
}

# Blocking issues without an ongoing outage. The text must still be true at the dataset's
# reference time (when the ticket is scored), so it names a date after that time: {reopen}.
NOT_NOW: dict[str, dict[str, list[str]]] = {
    "terminal_wont_boot": {"fluent": ["We're closed for renovation until {reopen}, so no customers are affected yet, but it has to work before we reopen.",
                                      "We're on our annual holiday and reopen on {reopen}; it must be working by then."],
                           "limited": ["Shop is closed for holiday, we open again {reopen}. Must work before."]},
    "card_reader_declines": {"fluent": ["We're closed for renovation until {reopen}, so nobody is affected yet, but we need it fixed before we reopen.",
                                        "We found this while preparing to reopen after our holiday on {reopen}."],
                             "limited": ["Shop is closed now for renovation, we open {reopen}. Please fix before."]},
    "go_live_blocked": {"fluent": ["We open our doors for the first time on {reopen}, so we need this sorted before then.",
                                   "We're planning to start selling on {reopen}, so we need this before then."],
                        "limited": ["We start to sell on {reopen}, need this before."]},
}

CHANNEL_SWITCH = {
    1: {"fluent": ["I already tried calling your support line about this.",
                   "I tried the chat on your website first, but it got nowhere."],
        "limited": ["I try to call support already."]},
    2: {"fluent": ["I've already called your support line and tried the chat on your website.",
                   "I called twice and also tried the chat, and nobody could fix it."],
        "limited": ["I call and also try the chat already, nobody help."]},
}

REPEATED_EXPLANATION = {
    "fluent": ["I've had to explain this whole problem again from the start to every new person.",
               "Every time someone new picks this up I have to explain everything again.",
               "I have now explained this already to several of your colleagues."],
    "limited": ["Every new person I must explain again from start.",
                "I explain again and again the same problem."],
}

ORDINAL = {1: "second", 2: "third", 3: "fourth", 4: "fifth"}

MENTION_PRIOR = {
    "fluent": ["This is the {ordinal} time I'm contacting you about {short}.",
               "I've opened a ticket about {short} before, and it's back.",
               "Writing again about {short} - the earlier fix didn't last."],
    "fluent_polite": ["Sorry to bother you again - this is the {ordinal} time I'm writing about {short}.",
                      "Apologies for writing again; this is my {ordinal} message about {short}, and it still isn't resolved."],
    "limited": ["This is {ordinal} time I write about this problem.",
                "Same problem like before, again."],
}

SECONDARY_INTRO = {
    "fluent": ["Also, a separate question:", "While I'm writing - something else:", "One more thing, unrelated:"],
    "limited": ["Also other thing:", "And other question:"],
}

GREETING = {
    "fluent": ["Hello,", "Hi,", "Good morning,", "Hi support,"],
    "limited": ["Hello,", "Hi,"],
}

# Emotion is style only: it never changes the gold CES.
EMOTION_OPEN = {
    0: {"fluent": [""], "limited": [""]},
    1: {"fluent": ["This is getting a bit frustrating.", "Not ideal, to be honest."], "limited": ["This is not good."]},
    2: {"fluent": ["I'm honestly quite annoyed.", "This is really frustrating for us."], "limited": ["I am very not happy."]},
    3: {"fluent": ["This is UNACCEPTABLE.", "I am absolutely furious!", "What a joke of a service!"],
        "limited": ["This is VERY BAD!!", "I am very angry!!"]},
}

EMOTION_CLOSE = {
    0: {"fluent": ["Thanks in advance.", "Thank you for your help.", "Kind regards."], "limited": ["Thank you."]},
    1: {"fluent": ["Please let me know soon.", "Thanks."], "limited": ["Please answer soon."]},
    2: {"fluent": ["Please sort this out.", "I expect an answer today."], "limited": ["Please fix fast."]},
    3: {"fluent": ["FIX THIS NOW!", "If this isn't fixed today we'll look at other providers!"],
        "limited": ["FIX NOW PLEASE!!"]},
}

FOLLOW_UP = {
    0: {"fluent": ["Hi, just checking whether there's any update on this? Thanks.",
                   "Hello, is there any news on this ticket? Thank you.",
                   "Just following up on this, thanks.",
                   "Hello again - could someone give me a short update when possible?",
                   "Hi, I wanted to check if you need anything else from us. Thanks!"],
        "limited": ["Hello, any news please?", "Hello, please you have answer for me?"]},
    1: {"fluent": ["Any update? We still have the same problem.", "Still waiting for an answer here.",
                   "Could someone please get back to me? The problem is still there.",
                   "Following up again - no change on our side."],
        "limited": ["Still same problem. Any news?", "Problem is still there. You have news?"]},
    2: {"fluent": ["Still no update? This is taking far too long.", "Hello?? We are still waiting.",
                   "When will someone actually look at this?",
                   "Please respond, this is dragging on."],
        "limited": ["Still nothing? It take too long.", "Why so long? Nobody write me back."]},
    3: {"fluent": ["STILL NOTHING?! This is ridiculous.", "Is anyone actually reading this?!",
                   "Unbelievable. Still no real answer!",
                   "I want a manager to look at this NOW."],
        "limited": ["STILL NOTHING!! Why nobody answer?", "HELLO?? We wait and wait!!"]},
}

THANKS = {"fluent": ["Thanks, that worked.", "Great, it works again. Thanks!", "Thank you, sorted."],
          "limited": ["Thank you, now it work."]}

AGENT_ACK = ["Hi {customer}, thanks for reaching out. We're looking into this and will get back to you shortly.",
             "Hi {customer}, thanks for your message. I'm checking this with the team now."]

AGENT_HANDOFF_OUT = ["Hi {customer}, I'm passing this on to our {next_team} team, who can help you further.",
                     "Thanks {customer}. This needs our {next_team} team, so I'm transferring your ticket to them."]

AGENT_HANDOFF_IN = ["Hi {customer}, {agent} from the {team} team here. I've taken over your ticket and I'm looking into it.",
                    "Hello {customer}, this is {agent} ({team}). I'll be handling your case from now on."]

INTERNAL_NOTE = ["Reassigning to {next_team}.", "Escalating to {next_team} - out of scope for {team}."]

# People and places
FIRST_NAMES = ["Lotte", "Pieter", "Sofie", "Jens", "Marie", "Thomas", "Elise", "Mathieu", "Camille", "Lucas",
               "Hanne", "Bram", "Nora", "Arne", "Julie", "Wout", "Ines", "Karim", "Fatima", "Youssef", "Ana",
               "Dimitri", "Charlotte", "Robbe", "Amélie", "Senne", "Louise", "Nicolas", "Eva", "Jonas",
               "Mila", "Victor", "Lena", "Hugo", "Zoë", "Ruben", "Chloé", "Milan", "Sara", "Emre"]
LAST_NAMES = ["Peeters", "Janssens", "Maes", "Jacobs", "Mertens", "Willems", "Claes", "Goossens", "Wouters",
              "De Smet", "Dubois", "Lambert", "Dupont", "Martin", "Leroy", "Simon", "Laurent", "Lefebvre",
              "El Amrani", "Yilmaz", "Vermeulen", "Van Damme", "Hermans", "Renard"]
SHOP_PREFIX = ["Bakkerij", "Café", "Boulangerie", "Koffiebar", "Pâtisserie", "Tearoom", "Brasserie", "Bistro"]
SHOP_NAME = ["De Gouden Korst", "Le Moulin", "Het Hoekje", "Chez Nina", "Den Bakker", "La Tartine", "Mokka",
             "De Vlaamse Kroon", "Le Petit Four", "Het Zuurdesem", "Sint-Pieter", "Les Halles", "De Kaai",
             "Bonbon", "Het Molenhuis", "Le Croissant", "De Zoete Inval", "Café Central", "Het Pleintje",
             "La Fournée", "De Linde", "Kruimel", "Le Comptoir", "De Haven", "Sucre", "Het Station"]
CITIES = ["Brussels", "Ghent", "Antwerp", "Leuven", "Liège", "Bruges", "Namur", "Mechelen", "Hasselt", "Kortrijk"]

AGENTS = [
    {"name": "Emma Verhoeven", "team": "Customer Care"},
    {"name": "Jonas Lemaire", "team": "Customer Care"},
    {"name": "Sarah Coppens", "team": "Billing"},
    {"name": "Kevin Pauwels", "team": "Hardware"},
    {"name": "Laura Michel", "team": "Hardware"},
    {"name": "Nathalie Gilles", "team": "Onboarding"},
    {"name": "Tom De Wolf", "team": "Technical Support L2"},
    {"name": "Ilse Bogaert", "team": "Integrations"},
]

TOPIC_TEAM = {"billing": "Billing", "hardware": "Hardware", "onboarding": "Onboarding", "other": "Integrations"}
