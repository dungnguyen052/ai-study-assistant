import type { ReactNode } from 'react';
import { useRouter, type Href, usePathname } from 'expo-router';
import { Pressable, ScrollView, Text, View, useWindowDimensions } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { C } from '../theme/tokens';
import { useAuth } from '../lib/auth';

const navigation = [
  { label: 'Trang chủ', icon: '⌂', path: '/' },
  { label: 'Môn học', icon: '▤', path: '/courses' },
  { label: 'Tài liệu', icon: '▣', path: '/documents' },
  { label: 'Ghi chú', icon: '✎', path: '/notes' },
  { label: 'Luyện tập', icon: '◈', path: '/practice' },
  { label: 'Gia sư AI', icon: '✦', path: '/tutor' },
  { label: 'Tiến độ', icon: '▥', path: '/progress' },
  { label: 'Hồ sơ', icon: '◉', path: '/profile' },
];

function Nav({ compact, navigate }: { compact: boolean; navigate: (path: Href) => void }) {
  const path = usePathname();
  const items = compact ? navigation.filter((item) => item.path !== '/profile') : navigation;
  return <View style={compact ? { flexDirection: 'row', justifyContent: 'space-around', backgroundColor: C.white, paddingTop: 11, paddingBottom: 7, borderTopWidth: 1, borderColor: C.stroke } : { gap: 7 }}>
    {items.map(item => {
      const selected = path === item.path || (item.path === '/courses' && path.startsWith('/course/'));
      return <Pressable key={item.path} onPress={() => navigate(item.path as Href)} accessibilityRole="button" accessibilityLabel={item.label} accessibilityState={{ selected }} style={compact ? { flex: 1, alignItems: 'center', justifyContent: 'center', minHeight: 40, gap: 3 } : { flexDirection: 'row', alignItems: 'center', padding: 12, borderRadius: 14, gap: 12, backgroundColor: selected ? '#E9EDFF' : 'transparent' }}>
        <Text style={{ color: selected ? C.indigo : C.muted, fontSize: compact ? 23 : 20, fontWeight: selected ? '800' : '500' }}>{item.icon}</Text>
        <Text style={{ color: selected ? C.indigo : C.muted, fontSize: compact ? 10 : 13, fontWeight: selected ? '800' : '600' }}>{item.label}</Text>
      </Pressable>;
    })}
  </View>;
}

export function Shell({ children, interceptNavigation }: { children: ReactNode; interceptNavigation?: (open: () => void) => void }) {
  const router = useRouter();
  const { width } = useWindowDimensions();
  const wide = width >= 860;
  const { demo, user } = useAuth();
  const account = <Text numberOfLines={1} style={{ backgroundColor: demo ? C.softYellow : C.softMint, paddingVertical: 7, paddingHorizontal: 12, color: C.ink, borderRadius: 20, fontSize: 11, overflow: 'hidden' }}>{demo ? 'Bản xem trước' : `Xin chào, ${user?.full_name.split(' ').pop() || 'bạn'}`}{wide ? '' : ' ›'}</Text>;

  function navigate(path: Href) {
    const open = () => router.navigate(path);
    if (interceptNavigation) interceptNavigation(open);
    else open();
  }
  return <SafeAreaView style={{ flex: 1, backgroundColor: C.paper }} edges={['top', 'bottom']}>
    <View style={{ flex: 1, flexDirection: 'row', width: '100%' }}>
      {wide && <View style={{ width: 236, padding: 22, paddingTop: 28, borderRightWidth: 1, borderColor: C.stroke, backgroundColor: '#FFFDF9', justifyContent: 'space-between' }}>
        <View style={{ gap: 40 }}>
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: 12 }}><View style={{ width: 37, height: 37, borderRadius: 13, backgroundColor: C.indigo, alignItems: 'center', justifyContent: 'center' }}><Text style={{ color: C.white, fontSize: 20 }}>✦</Text></View><View><Text style={{ fontSize: 15, color: C.ink, fontWeight: '900' }}>AI Study</Text><Text style={{ fontSize: 12, color: C.muted }}>Assistant</Text></View></View>
          <Nav compact={false} navigate={navigate}/>
        </View>
        <View style={{ padding: 15, backgroundColor: C.softYellow, borderRadius: 18 }}><Text style={{ fontSize: 13, fontWeight: '800', color: C.ink }}>Mỗi ngày, một chút tiến bộ ♡</Text><Text style={{ fontSize: 12, marginTop: 5, lineHeight: 19, color: C.muted }}>Góc học nhỏ của riêng bạn.</Text></View>
      </View>}
      <View style={{ flex: 1 }}>
        <ScrollView contentContainerStyle={{ width: '100%', maxWidth: 1200, alignSelf: 'center', paddingHorizontal: wide ? 38 : 18, paddingTop: wide ? 32 : 20, paddingBottom: 42 }}>
          <View style={{ marginBottom: 24, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 10 }}>
            <Text style={{ color: C.indigo, fontWeight: '900', fontSize: 14 }}>{wide ? 'GÓC HỌC CỦA BẠN' : '✦ AI Study Assistant'}</Text>
            {wide ? account : <Pressable accessibilityRole="button" accessibilityLabel="Hồ sơ" onPress={() => navigate('/profile')} style={{ flexShrink: 1, minHeight: 40, justifyContent: 'center' }}>{account}</Pressable>}
          </View>
          {children}
        </ScrollView>
        {!wide && <Nav compact navigate={navigate}/>}
      </View>
    </View>
  </SafeAreaView>;
}
