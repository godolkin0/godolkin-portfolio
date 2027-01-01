// Everything that changes from one installer to the next lives here: name,
// colours, prices, opening hours, privacy details. The form, the engine, the
// API and the sales panel all read this file and nothing else.
//
// `null` means "not provided" and the matching piece of interface disappears.
// Nothing in here may be a secret: this file is served to every visitor.

export const CONFIG = {
  brand: {
    name: "Stima Solare",
    logoUrl: null, // keep the file on this site: the privacy notice says nothing is loaded from elsewhere
    phone: null, // e.g. "+39 0521 000000": shown as "call us" and on errors
    email: null,
    site: "https://godolkin.dev",
    // Shown across the top of the page. null on a real installer's site.
    ribbon: "Versione dimostrativa: le richieste arrivano a Godolkin, non a un installatore.",
  },

  // CSS custom properties, applied over the defaults in style.css.
  theme: {},

  // Used to tell a lead near the workshop from one at the other end of Italy.
  // null switches the distance check off.
  base: null, // e.g. { name: "Parma", lat: 44.8, lon: 10.33, radiusKm: 120 }

  // -------------------------------------------------------------- prices ---
  // PLACEHOLDERS. Public Italian market ranges collected in December 2026, not
  // the price list of any company. Replace them with the installer's own
  // figures before a real customer sees them.
  //
  // Each row is [size, lowest price, highest price]. Sizes in between are
  // interpolated, so four or five rows are enough.
  prices: {
    status: "indicativi",
    updated: "2026-12",
    // Turnkey, VAT at 10% included. Size in kWp.
    home: [
      [3, 5800, 7800],
      [6, 8900, 12000],
      [10, 13500, 18000],
      [20, 24000, 32000],
    ],
    // Added on top of the panels, VAT at 10% included. Size in usable kWh.
    battery: [
      [5, 2800, 4000],
      [10, 4800, 6800],
      [13.5, 7000, 9000],
      [27, 13500, 17500],
    ],
    // Turnkey, VAT excluded. Size in kWp.
    business: [
      [6, 7800, 10500],
      [25, 21000, 26000],
      [60, 46000, 57000],
      [100, 72000, 88000],
      [250, 165000, 200000],
      [500, 320000, 390000],
    ],
    flatRoof: 0.06, // ballast and tilted frames, as a share of the panels
    optimizer: [45, 70], // per panel, only when the roof has some shade
    upkeepHome: 80, // euro a year: checks, cleaning, insurance
    upkeepBusinessPerKwp: 12,
  },

  // ------------------------------------------------------------- hardware ---
  panel: { watt: 450, m2Pitched: 2.4, m2Flat: 4 },
  batterySizes: [5, 10, 13.5, 27],
  // Inverter and battery makes this installer fits. The customer is never asked
  // to choose: the result page says the call will tell them which one suits
  // them, and the caller sees which to propose. `when` lists the answers that
  // speak for a make, `why` is what to say. Empty: no make is mentioned.
  // e.g. { name: "Marca A", when: { ombra: ["poca", "molta"] }, why: "il tetto ha ombra" }
  systems: [],
  limits: { homeKwp: 20, businessKwp: 500, minPanels: 6 },
  // Yearly production to aim for, against yearly consumption. Above 1 for homes
  // because the last panels are the cheapest and winters are short of sun.
  sizing: { home: 1.25, homeBattery: 1.4, business: 0.9 },

  // --------------------------------------------------------------- energy ---
  energy: {
    // What a kWh not bought from the grid is worth. Deliberately under today's
    // reference price (ARERA, protected customers, Q4 2026: 0.434 euro taxes
    // included, 0.316 the quarter before), because the saving has to hold for
    // twenty years and not for one winter.
    homePrice: 0.3,
    businessPrice: 0.22, // VAT excluded. To be confirmed with real bills.
    // Guaranteed minimum price of the GSE "ritiro dedicato" for 2026.
    exportPrice: 0.0475,
    // What a home bill contains that solar does not remove, euro a year:
    // fixed charges plus the TV licence.
    homeFixed: 290,
    businessFixed: 600,
    degradation: 0.005,
    years: 20,
  },

  // ------------------------------------------------------------------ tax ---
  // Home renovation deduction for money spent in 2027: 50% on the main home, 36%
  // on any other. Final Senate vote 29 December 2026, in force since 1 January
  // 2027. The rates are set one year at a time, so check them again every winter.
  tax: {
    status: "Legge di Bilancio 2027, per le spese del 2027",
    mainHome: 0.5,
    otherHome: 0.36,
    cap: 96000,
    years: 10,
  },

  // -------------------------------------------------------------- privacy ---
  legal: {
    controller: "Godolkin",
    contact: "godolkin0@gmail.com",
    retentionMonths: 12,
    // Bump this whenever the wording next to the call-back choice changes. It
    // is stored with each request as proof of what the person agreed to.
    consentVersion: "2026-12-28",
  },

  panelUrl: "https://godolkin.dev/solare/pannello/",
};

// The one sentence that has to be provable later: the person asked to be
// called. Shown on the form and stored with the request, word for word.
export const CALLBACK_TEXT =
  "Chiedo di essere richiamato al numero indicato per parlare di questa stima.";
export const MARKETING_TEXT =
  "Voglio ricevere anche offerte e novità sul fotovoltaico. Facoltativo.";
