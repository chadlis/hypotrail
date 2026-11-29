type JourneyPanelMessage = Record<string, unknown> & { v: 2; type: string };

type JourneyPanelProtocol = {
  VERSION: number;
  envelope(type: string, fields?: Record<string, unknown>): unknown;
  validateIncoming(value: unknown): JourneyPanelMessage | null;
  validateOutgoing(value: unknown): JourneyPanelMessage | null;
};

// The document supplies the compiled host factory before loading this classic script.
declare const journeyPanelProtocol: JourneyPanelProtocol;
const Hypotrail = { protocol: journeyPanelProtocol };

Object.defineProperty(globalThis, "Hypotrail", { value: Hypotrail });
