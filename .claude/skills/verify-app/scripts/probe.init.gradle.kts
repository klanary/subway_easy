// 점검용 앱을 만든다: 이 PC의 고장 난 서버(probe.py serve)를 보고, 이름이 달라 원래 앱을 덮지 않는다.
// local.properties와 평소 빌드 결과(app/build/outputs)는 건드리지 않는다.
gradle.beforeProject {
    if (path == ":app") {
        layout.buildDirectory.set(file("build/probe"))
        pluginManager.withPlugin("com.android.application") {
            val android = extensions.getByName("android")
            fun Any.call(name: String, vararg args: Any): Any? =
                javaClass.methods.first { m ->
                    m.name == name && m.parameterCount == args.size &&
                        m.parameterTypes.zip(args).all { (t, a) -> t.isInstance(a) }
                }.invoke(this, *args)
            afterEvaluate {
                val types = android.call("getBuildTypes") as NamedDomainObjectContainer<*>
                val debug = types.getByName("debug")
                debug.call("setApplicationIdSuffix", ".probe")
                debug.call("buildConfigField", "String", "SERVER_BASE_URL", "\"http://10.0.2.2:8000/\"")
            }
        }
    }
}
