// 점검용 앱을 만든다: 점검 서버(18000번)를 보고, 이름이 달라 원래 앱을 덮지 않고, 한글 입력기가 들어 있다.
// local.properties와 평소 빌드 결과(app/build/outputs)는 건드리지 않는다.
val probeApp = File(System.getenv("VERIFY_PROBE_APP") ?: error("verify.py up으로 빌드한다"))
val serverUrl: String = System.getenv("VERIFY_SERVER_URL") ?: error("verify.py up으로 빌드한다")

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
            val debugSources = (android.call("getSourceSets") as NamedDomainObjectContainer<*>).getByName("debug")
            debugSources.call("getManifest")!!.call("srcFile", File(probeApp, "AndroidManifest.xml"))
            debugSources.call("getJava")!!.call("srcDir", probeApp)
            debugSources.call("getRes")!!.call("srcDir", File(probeApp, "res"))
            afterEvaluate {
                val types = android.call("getBuildTypes") as NamedDomainObjectContainer<*>
                val debug = types.getByName("debug")
                debug.call("setApplicationIdSuffix", ".probe")
                debug.call("buildConfigField", "String", "SERVER_BASE_URL", "\"$serverUrl\"")
            }
        }
    }
}
