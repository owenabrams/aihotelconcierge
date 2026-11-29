import { immersiveCapability, type ImmersiveCapability } from "../maps/providers/capabilities";

/** Engine-free support check for the explicit 3D entry action. */
export function globeSupport(): ImmersiveCapability { return immersiveCapability(); }
