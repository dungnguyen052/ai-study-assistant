import { memo } from "react";
import { View } from "react-native";
import { SvgXml } from "react-native-svg";
import { C } from "../theme/tokens";
import { icons } from "../theme/icons";
import * as art from "../theme/illustrations";

export const Icon = memo(function Icon({ name, size = 19, color = C.ink }: { name: string; size?: number; color?: string }) {
  const paths = icons[name] ?? icons.circle;
  const xml = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">${paths}</svg>`;
  return <SvgXml xml={xml} width={size} height={size} color={color} />;
});

export const Illustration = memo(function Illustration({ name, width, height }: { name: "study" | "hello"; width: number; height: number }) {
  return <SvgXml xml={art[name]} width={width} height={height} />;
});

const covers = [art.course0, art.course1, art.course2];
const tints = [C.softMint, C.lavender, C.softPeach];
export function courseTint(index: number) {
  return tints[Math.abs(index) % tints.length];
}
export const CourseArt = memo(function CourseArt({ index, height }: { index: number; height: number }) {
  return <View style={{ width: "100%", backgroundColor: courseTint(index), height, justifyContent: "center" }}>
    <SvgXml xml={covers[Math.abs(index) % covers.length]} width="100%" height={height} />
  </View>;
});

export function BrandMark({ size = 44 }: { size?: number }) {
  return <SvgXml xml={art.mark} width={size} height={size * 0.9} />;
}

export function Avatar({ size = 42 }: { size?: number }) {
  return <View style={{ width: size, height: size, backgroundColor: "#FFE1BE", borderRadius: size / 2, overflow: "hidden" }}>
    <SvgXml xml={art.avatar} width={size} height={size} />
  </View>;
}
