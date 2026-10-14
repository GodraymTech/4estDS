/**
 * 运行环境抽象(为桌面壳 Tauri 预留防腐缝)。
 * 业务代码经此判断能力, 不直接读 window 专有对象;
 * 桌面壳日后注入原生实现(文件读写 / 离线瓦片), Web 用浏览器默认。
 */
export type Platform = "web" | "desktop";

export function currentPlatform(): Platform {
  // Tauri 注入全局 __TAURI__; 无则为 Web。仅探测存在性, 不耦合具体 API。
  const w = globalThis as Record<string, unknown>;
  return "__TAURI__" in w ? "desktop" : "web";
}

export const isDesktop = (): boolean => currentPlatform() === "desktop";
export const isWeb = (): boolean => currentPlatform() === "web";

/**
 * 将用户输入的路径字符串（Windows 格式、引号包裹、file:// 前缀）规范化为 WSL / Linux 路径。
 * 示例:
 *   "C:\Users\ray\Desktop\test.shp" -> "/mnt/c/Users/ray/Desktop/test.shp"
 *   'D:/data/forest.geojson' -> "/mnt/d/data/forest.geojson"
 *   '/home/ray/data.shp' -> "/home/ray/data.shp"
 */
export function normalizeUserPath(raw: string): string {
  let val = (raw || "").trim();
  if (val.startsWith("file://")) {
    val = val.slice(7);
  }
  if (
    (val.startsWith('"') && val.endsWith('"')) ||
    (val.startsWith("'") && val.endsWith("'")) ||
    (val.startsWith("“") && val.endsWith("”")) ||
    (val.startsWith("‘") && val.endsWith("’"))
  ) {
    val = val.slice(1, -1).trim();
  }
  const winMatch = val.match(/^([a-zA-Z]):[/\\](.*)$/);
  if (winMatch) {
    const drive = winMatch[1].toLowerCase();
    const rest = winMatch[2].replace(/\\/g, "/");
    return `/mnt/${drive}/${rest}`;
  }
  return val.replace(/\\/g, "/");
}
