import { Text, View } from "react-native";
import { Shell } from "../src/components/shell";
import { Card, Heading, Pill } from "../src/components/ui";
import { C } from "../src/theme/tokens";

export default function Progress() {
  const bars = [38, 65, 50, 84, 58, 100, 72];
  return (
    <Shell>
      <Heading sub="Hãy nhìn lại những bước nhỏ mà bạn đã đi qua.">
        Tiến độ học tập 🌿
      </Heading>
      <Pill tint={C.softYellow}>
        Thống kê minh họa · chưa có API lịch sử học tập
      </Pill>
      <View
        style={{
          flexDirection: "row",
          flexWrap: "wrap",
          gap: 12,
          marginTop: 20,
          marginBottom: 20,
        }}
      >
        {[
          ["24 giờ", "Thời gian học", "#E7ECFF"],
          ["18", "Buổi luyện tập", "#E5F3E9"],
          ["36", "Tài liệu đã xem", "#FFF0D1"],
        ].map(([amount, label, bg]) => (
          <Card key={label} tint={bg} style={{ flexGrow: 1, minWidth: 140 }}>
            <Text style={{ color: C.indigo, fontSize: 31, fontWeight: "900" }}>
              {amount}
            </Text>
            <Text style={{ marginTop: 5, color: C.ink, fontSize: 13 }}>
              {label}
            </Text>
          </Card>
        ))}
      </View>
      <Card style={{ gap: 18, maxWidth: 700 }}>
        <Text style={{ fontSize: 18, fontWeight: "900", color: C.ink }}>
          Những ngày chăm chỉ của bạn
        </Text>
        <View
          style={{
            height: 195,
            flexDirection: "row",
            gap: 14,
            justifyContent: "space-between",
            alignItems: "flex-end",
          }}
        >
          {bars.map((bar, i) => (
            <View key={i} style={{ alignItems: "center", gap: 9, flex: 1 }}>
              <View
                style={{
                  height: `${bar}%`,
                  width: "90%",
                  backgroundColor: i === 5 ? C.indigo : "#C8D3FF",
                  borderRadius: 9,
                }}
              />
              <Text style={{ color: C.muted, fontSize: 11 }}>
                {["T2", "T3", "T4", "T5", "T6", "T7", "CN"][i]}
              </Text>
            </View>
          ))}
        </View>
      </Card>
      <Text style={{ color: C.muted, marginTop: 20, fontSize: 12 }}>
        Sau này dữ liệu thật sẽ lấy từ các hoạt động học và kết quả quiz trên
        server.
      </Text>
    </Shell>
  );
}
