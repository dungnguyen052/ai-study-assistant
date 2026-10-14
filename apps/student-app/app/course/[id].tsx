import { useLocalSearchParams, useRouter } from 'expo-router';
import { useEffect, useState } from 'react';
import { Pressable, Text, View } from 'react-native';
import { Shell } from '../../src/components/shell';
import { Card, Heading, Label, Pill } from '../../src/components/ui';
import { C } from '../../src/theme/tokens';
import { sampleCourses } from '../../src/data/demo';
import { useAuth } from '../../src/lib/auth';
import { request, type Course } from '../../src/lib/api';

export default function CourseSpace() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const { demo, token } = useAuth();
  const [liveCourse, setLiveCourse] = useState<Course | null>(null);
  useEffect(() => { if (token && id) request<Course>(`/courses/${id}`, token).then(setLiveCourse).catch(() => setLiveCourse(null)); }, [token, id]);
  const course = demo ? sampleCourses.find(c => c.id === id) : liveCourse;
  const router = useRouter();
  return <Shell><Pressable onPress={() => router.push('/courses')} style={{ marginBottom: 18 }}><Text style={{ color: C.indigo, fontWeight: '800' }}>← Môn học của tôi</Text></Pressable>
    <Heading sub="Một nơi để bắt đầu, lưu giữ và tiếp tục hành trình học.">{course?.title ?? 'Không gian học tập'} ✨</Heading>
    <Card tint={C.softPeach} style={{ minHeight: 155, marginBottom: 19, justifyContent: 'space-between' }}><Pill tint={C.white}>KHU VƯỜN KIẾN THỨC</Pill><Text style={{ fontWeight: '900', color: C.ink, fontSize: 21 }}>“Đi từng bước nhỏ, rồi bạn sẽ đi rất xa.”</Text><Text style={{ fontSize: 24, alignSelf: 'flex-end' }}>🌱 📖</Text></Card>
    <Label>Trong môn học này</Label><View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 12, marginTop: 16 }}>
      {[
        { title: 'Tài liệu', desc: 'Tải lên và sắp xếp', path: '/documents', bg: '#E7ECFF', sign: '▣' },
        { title: 'Ghi chú', desc: 'Lưu điều quan trọng', path: '/notes', bg: '#E6F5E9', sign: '✎' },
        { title: 'Luyện tập', desc: 'Một chút thử thách', path: '/practice', bg: '#FFF0CD', sign: '◈' },
        { title: 'Trợ lý AI', desc: 'Sẽ phát triển ở giai đoạn AI', path: '/tutor', bg: '#F9E2DC', sign: '✧' }
      ].map(item => <Pressable key={item.title} onPress={() => router.push(item.path as never)} style={{ width: '47%', flexGrow: 1, backgroundColor: item.bg, padding: 18, borderRadius: 17, minHeight: 118, justifyContent: 'space-between' }}><Text style={{ fontSize: 29, color: C.indigo }}>{item.sign}</Text><View><Text style={{ color: C.ink, fontSize: 16, fontWeight: '900' }}>{item.title} ↗</Text><Text style={{ color: C.muted, fontSize: 11, marginTop: 4 }}>{item.desc}</Text></View></Pressable>)}
    </View>
    <Text style={{ color: C.muted, fontSize: 12, marginTop: 22 }}>Đây là trang không gian học ở phiên bản nền tảng. Nội dung bài học, tiến độ và liên kết dữ liệu theo môn sẽ được bổ sung theo sprint.</Text>
  </Shell>;
}
