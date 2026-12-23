package io.github.klanary.jigeumchulbal.data.local

import android.content.Context
import androidx.room.Database
import androidx.room.Room
import androidx.room.RoomDatabase
import io.github.klanary.jigeumchulbal.routine.RoutineDao
import io.github.klanary.jigeumchulbal.routine.RoutineEntity

/**
 * 버전 2: 재설계로 내 장소·즐겨찾는 역을 빼고 자주 가는 경로를 역 id로 바꿨다. 버전 3: 루틴 표를 더했다.
 * 둘 다 배포 전이라 마이그레이션 없이 옛 데이터를 지운다(재설계 스펙 7).
 * 버전 4: 즐겨찾는 역·최근 경로(수동 검토 2026-11-22). 루틴을 지키려고 [MIGRATION_3_4]로 올린다.
 */
@Database(
    entities = [
        FavoriteRouteEntity::class,
        RouteUsageEntity::class,
        RecentSearchEntity::class,
        RoutineEntity::class,
        FavoriteStationEntity::class,
        RecentRouteEntity::class,
    ],
    version = 4,
    exportSchema = false,
)
abstract class AppDatabase : RoomDatabase() {
    abstract fun favoriteRouteDao(): FavoriteRouteDao

    abstract fun recentSearchDao(): RecentSearchDao

    abstract fun routineDao(): RoutineDao

    abstract fun favoriteStationDao(): FavoriteStationDao

    abstract fun recentRouteDao(): RecentRouteDao
}

/**
 * 옛 데이터를 지우는 것은 공개 전 버전(1·2)뿐이다. v0.1.0(버전 4)부터는 사용자의 루틴이 들어 있으므로, 버전을 올릴 때
 * 옮기는 방법(Migration)을 반드시 더한다. 빠뜨리면 지우지 않고 오류가 난다.
 */
fun appDatabaseBuilder(context: Context, name: String): RoomDatabase.Builder<AppDatabase> =
    Room.databaseBuilder(context, AppDatabase::class.java, name)
        .addMigrations(MIGRATION_3_4)
        .fallbackToDestructiveMigrationFrom(dropAllTables = true, 1, 2)
