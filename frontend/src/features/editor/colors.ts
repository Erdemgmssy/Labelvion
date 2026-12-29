const hueBands = [155, 27, 215, 54, 286, 5, 184, 107, 252, 331, 75, 128];

export function labelColor(id: string, order?: number): string {
  let hash = 0x811c9dc5;
  for (const character of id) hash = Math.imul(hash ^ character.charCodeAt(0), 0x01000193);
  const value = hash >>> 0;
  const hue = order === undefined ? value % 360 : hueBands[order % hueBands.length] + (value % 13) - 6;
  return `hsl(${hue} ${74 + ((value >>> 8) % 15)}% ${62 + ((value >>> 16) % 11)}%)`;
}
