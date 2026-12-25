# 라이브러리(Retrofit, kotlinx.serialization, Room, Navigation)가 필요한 규칙은 각자 들고 온다.
# 앱이 죽었을 때 기록의 줄 번호를 남긴다. 줄인 이름은 app/build/outputs/mapping/release/mapping.txt로 되돌린다.
-keepattributes SourceFile,LineNumberTable
-renamesourcefileattribute SourceFile
