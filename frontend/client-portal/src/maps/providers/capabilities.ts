export type ImmersiveCapability = { supported: boolean; reason: string | null };
type NavigatorWithConnection = Navigator & { connection?: { saveData?: boolean } };

let cachedImmersiveCap: ImmersiveCapability | null = null;

/** Does not import a renderer or issue a provider request. */
export function immersiveCapability(): ImmersiveCapability {
  if (typeof window === "undefined") return { supported: false, reason: "3D maps are available in a browser only." };
  if (cachedImmersiveCap !== null) return cachedImmersiveCap;
  try {
    const canvas = document.createElement("canvas");
    const gl = (canvas.getContext("webgl2") ||
      canvas.getContext("webgl") ||
      canvas.getContext("experimental-webgl")) as WebGLRenderingContext | null;
    if (!gl) return { supported: false, reason: "This device does not support WebGL graphics required for 3D maps." };
    try {
      gl.getExtension?.("WEBGL_lose_context")?.loseContext();
    } catch {
      // ignore in test mocks
    }
  } catch {
    return { supported: false, reason: "This device does not support WebGL graphics required for 3D maps." };
  }
  cachedImmersiveCap = { supported: true, reason: null };
  return cachedImmersiveCap;
}
