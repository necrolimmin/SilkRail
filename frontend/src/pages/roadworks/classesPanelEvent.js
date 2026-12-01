/** The profile menu opens the panel of the classification on the map (Header -> openClassesPanel -> MapPage). */
export const CLASSES_EVENT = "rv:classes-panel";
export const openClassesPanel = () => window.dispatchEvent(new Event(CLASSES_EVENT));
/** The pages that show the map, where the panel opens. */
export const MAP_PATHS = ["/", "/roadworks"];
