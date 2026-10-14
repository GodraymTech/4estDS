import { describe, expect, it } from "vitest";
import { normalizeUserPath } from "./platform";

describe("normalizeUserPath", () => {
  it("Windows 盘符路径转换为 WSL /mnt 路径", () => {
    expect(normalizeUserPath("C:\\Users\\ray\\Desktop\\trees.shp")).toBe(
      "/mnt/c/Users/ray/Desktop/trees.shp"
    );
    expect(normalizeUserPath("d:/gis_data/boundary.geojson")).toBe(
      "/mnt/d/gis_data/boundary.geojson"
    );
    expect(normalizeUserPath("E:\\data\\phase.zip")).toBe(
      "/mnt/e/data/phase.zip"
    );
  });

  it("去除首尾双引号与单引号", () => {
    expect(normalizeUserPath('"C:\\Users\\ray\\data.geojson"')).toBe(
      "/mnt/c/Users/ray/data.geojson"
    );
    expect(normalizeUserPath("'D:\\test.shp'")).toBe(
      "/mnt/d/test.shp"
    );
    expect(normalizeUserPath('"/home/ray/data.geojson"')).toBe(
      "/home/ray/data.geojson"
    );
  });

  it("去除 file:// 协议头", () => {
    expect(normalizeUserPath("file:///home/ray/test.geojson")).toBe(
      "/home/ray/test.geojson"
    );
    expect(normalizeUserPath("file://C:\\data\\test.shp")).toBe(
      "/mnt/c/data/test.shp"
    );
  });

  it("标准 Linux 路径与反斜杠处理", () => {
    expect(normalizeUserPath("/home/ray/repos/4estDS/data/test.geojson")).toBe(
      "/home/ray/repos/4estDS/data/test.geojson"
    );
    expect(normalizeUserPath("   /home/ray/test.geojson   ")).toBe(
      "/home/ray/test.geojson"
    );
  });
});
