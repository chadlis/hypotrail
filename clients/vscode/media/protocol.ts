// The document supplies the compiled host factory before loading this classic script.
declare const journeyPanelProtocol: JourneyPanelProtocol;
const Hypotrail: HypotrailNamespace = { protocol: journeyPanelProtocol, copy: {}, components: {}, parts: {} };

Object.defineProperty(globalThis, "Hypotrail", { value: Hypotrail });
