"""Färdiga målgruppspaket för mAIca: (TOL-prefix, nya senaste dagarna, ICP, erbjudande)."""

PAKET = {
    "1. Kundtjänstassistent – butiker och webbshoppar": ("47", 0,
        "Små, självständiga butiker och webbshoppar (inte stora kedjor) som troligen får många kundfrågor om leverans, retur och produkter.",
        "Jag bygger en AI-assistent som svarar på vanliga kundfrågor i er e-post och chatt, så att ni sparar tid varje dag. Ni behåller kontrollen och godkänner svaren."),
    "2. Order- och kontorsassistent – grossister och tillverkare": ("46,10,31,32", 0,
        "Små grossister och tillverkare som hanterar beställningar, offerter och leveranser manuellt i e-post och Excel.",
        "Jag automatiserar beställningar och kontorsrutiner: orderbekräftelser, påminnelser och uppgifter som idag skrivs in för hand, utan att ni byter system."),
    "3. Recensionsassistent – restaurang, skönhet, hälsa": ("56,96,86,93,55", 0,
        "Små lokala företag, inte kedjor, som har många Google-recensioner men inte hinner svara på dem.",
        "Jag hjälper er att svara på Google-recensioner snabbt och vänligt. Ni får färdiga svarsförslag som ni godkänner med ett klick."),
    "4. Marknadsföringsassistent – nya bolag": ("", 90,
        "Nya småföretag som just startat och behöver bli synliga och få kunder.",
        "Jag hjälper er med marknadsföring med AI: texter, inlägg och utskick så att ni syns utan att lägga timmar på det."),
    "5. Hemsida med AI – nya bolag utan webbplats": ("", 90,
        "Nya bolag som ännu inte har någon hemsida.",
        "Jag hjälper er att få en enkel, snygg hemsida snabbt med hjälp av AI, så att kunderna hittar er från start."),
    "Egen": ("62", 90, "Små och nya IT-bolag", "Skriv vad du säljer"),
}

MODELLER = ["gemini-flash-latest", "gemini-3.5-flash", "gemini-3-flash-preview",
            "gemini-flash-lite-latest", "gemini-3.1-flash-lite", "gemini-4-hydrogen"]
