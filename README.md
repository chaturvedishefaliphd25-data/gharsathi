# GharSathi - Your home speaks. GharSathi remembers.

Voice-first household assistant for Indian families (Hindi / English / Hinglish).
Prototype for Scaler x Wispr Flow hackathon, Round 2.

## Run (one command)
    docker compose up --build
Then open http://localhost:3000 in Chrome. No API keys needed.

## Run without Docker
    pip install -r requirements.txt
    python server.py

## What works
- Mic button (browser speech recognition, labelled as the prototype fallback for Wispr Flow).
- Wispr Flow users can dictate straight into the editable text box - same pipeline.
- Rule-based Hindi/English/Hinglish understanding: add, remove, purchased, check stock, remind, show list.
- Unclear or low-confidence speech is never acted on; the app asks to repeat or edit.
- Duplicate items are not added twice. Purchased items go into inventory.
- Shared family list (switch member at top; list refreshes every few seconds).
- Data saved to a JSON file (Docker volume), so it persists.

## Try these
- Ghar mein doodh khatam hone wala hai, shopping list mein add kar do
- Add two packets of detergent
- Kal subah sabzi kharidni hai, remind me
- Do we have enough cooking oil?
- Detergent hata do, maine kharid liya
- Shopping list mein kya hai?

## Files
- server.py - API + language understanding + storage
- static/index.html - mobile-first UI
