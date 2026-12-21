// The one build entry point (engine/SPEC.md, step B). The same command for every project:
//
//   Unity -batchmode -quit -projectPath <fresh copy of engine/unity>
//         -executeMethod Interiors.Engine.HeadlessBuild.Run
//         -scene <run>/scene/scene.json [-out <run>/variants/webgl] [-preview <folder for check PNGs>] -logFile -
//
// In order: read and check scene.json and house.glb; make sure the project settings and the
// material library are in place; import house.glb with glTFast; assemble the scene (materials,
// colliders, lights, room names, visitor); check every piece landed where Python put it; save the
// scene; then the check pictures, the WebGL build and build_report.json.
//
// Exit codes: 0 built; 1 unexpected error; 2 scene.json or house.glb rejected;
// 3 a material is missing from the library; 4 WebGL build failed or WebGL support not installed.
//
// Interiors > Build From scene.json... runs the same code on a file a person picks, to look at a
// house in the editor. The pipeline never needs it.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using Debug = UnityEngine.Debug;

namespace Interiors.Engine
{
    public class SceneRejectedException : Exception
    {
        public SceneRejectedException(string message) : base(message) { }
    }

    public class BuildFailedException : Exception
    {
        public BuildFailedException(string message) : base(message) { }
    }

    public static class HeadlessBuild
    {
        public const string GeneratedDir = "Assets/Generated";
        const string SupportedSchema = "1."; // scene.json major version this build reads
        const float PlacementTolerance = 0.001f; // metres

        public static void Run()
        {
            int exit;
            try
            {
                string scene = GetArg("-scene") ?? throw new SceneRejectedException("missing -scene <scene.json>");
                Build(scene, GetArg("-out"), GetArg("-preview"));
                exit = 0;
            }
            catch (SceneRejectedException e) { Debug.LogError($"Interiors: scene rejected: {e.Message}"); exit = 2; }
            catch (MissingMaterialException e) { Debug.LogError($"Interiors: {e.Message}"); exit = 3; }
            catch (BuildFailedException e) { Debug.LogError($"Interiors: {e.Message}"); exit = 4; }
            catch (Exception e) { Debug.LogException(e); exit = 1; }
            if (Application.isBatchMode) EditorApplication.Exit(exit);
        }

        [MenuItem("Interiors/Build From scene.json...")]
        static void BuildFromMenu()
        {
            string path = EditorUtility.OpenFilePanel("Select scene.json (output/<drawing>/scene/scene.json)", "", "json");
            if (string.IsNullOrEmpty(path) || !EditorSceneManager.SaveCurrentModifiedScenesIfUserWantsTo()) return;
            try
            {
                var root = Build(path, null, null);
                Selection.activeGameObject = root;
                if (SceneView.lastActiveSceneView != null) SceneView.lastActiveSceneView.FrameSelected();
            }
            catch (Exception e)
            {
                Debug.LogException(e);
                EditorUtility.DisplayDialog("Interiors", e.Message, "OK");
            }
        }

        /// <summary>Builds the house described by scene.json into Assets/Generated/House.unity. Returns its root.</summary>
        public static GameObject Build(string scenePath, string outDir, string previewDir)
        {
            var watch = Stopwatch.StartNew();
            var warnings = new List<string>();

            // 1. read and check the input
            var scene = ReadScene(scenePath);
            string glbPath = Path.Combine(Path.GetDirectoryName(Path.GetFullPath(scenePath)), scene.geometry);
            if (!File.Exists(glbPath)) throw new SceneRejectedException($"{scene.geometry} not found next to {scenePath}");
            string sha = Sha256(glbPath);
            if (!string.Equals(sha, scene.geometry_sha256, StringComparison.OrdinalIgnoreCase))
                throw new SceneRejectedException($"{scene.geometry} is not the file scene.json was made with (sha256 {sha.Substring(0, 12)}...)");
            var variant = scene.variants[0];
            if (scene.variants.Count > 1)
                warnings.Add($"{scene.variants.Count} variants in scene.json; only '{variant.id}' is built so far");
            warnings.AddRange(scene.warnings ?? new List<string>());

            // 2. project settings and the material library
            ProjectSetup.EnsureAll();
            SceneAssembler.LoadMaterials(variant); // fail before importing anything

            // 3. import house.glb (glTFast's importer)
            AssetDatabase.DeleteAsset(GeneratedDir);
            ProjectSetup.EnsureFolder(GeneratedDir);
            string glbAsset = $"{GeneratedDir}/house.glb";
            File.Copy(glbPath, Path.GetFullPath(glbAsset), true);
            AssetDatabase.ImportAsset(glbAsset, ImportAssetOptions.ForceSynchronousImport | ImportAssetOptions.ForceUpdate);
            var glb = AssetDatabase.LoadAssetAtPath<GameObject>(glbAsset)
                      ?? throw new Exception("house.glb was not imported: is the glTFast package (com.unity.cloud.gltfast) installed?");
            var info = GlbInfo.Read(glbPath);

            // 4. assemble, 5. check where every piece landed
            var unityScene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            var root = SceneAssembler.Assemble(scene, variant, glb, info, GeneratedDir, out var stats);
            if (stats.unknownNodes.Count > 0)
                warnings.Add($"{stats.unknownNodes.Count} imported objects not found in house.glb's nodes, left as imported: " +
                             string.Join(", ", stats.unknownNodes.Take(5)));
            CheckPlacement(root, info);

            // 6. save the scene
            string scenePathInProject = $"{GeneratedDir}/House.unity";
            EditorSceneManager.SaveScene(unityScene, scenePathInProject);
            AssetDatabase.SaveAssets();

            // 7. check pictures, WebGL, report
            var pictures = string.IsNullOrEmpty(previewDir) ? new List<string>() : Previews.Write(root, previewDir);
            if (!string.IsNullOrEmpty(outDir)) BuildWebGL(scenePathInProject, outDir);

            var report = new JObject
            {
                ["project"] = scene.project,
                ["status"] = scene.status,
                ["variant"] = variant.id,
                ["pieces"] = stats.pieces,
                ["colliders"] = stats.colliders,
                ["lights"] = stats.lights,
                ["room_labels"] = stats.labels,
                ["seconds"] = Math.Round(watch.Elapsed.TotalSeconds, 1),
                ["webgl"] = string.IsNullOrEmpty(outDir) ? null : Path.GetFullPath(outDir),
                ["previews"] = new JArray(pictures.Select(p => (object)p).ToArray()),
                ["warnings"] = new JArray(warnings.Select(w => (object)w).ToArray()),
            };
            string reportDir = !string.IsNullOrEmpty(outDir) ? outDir : previewDir;
            if (!string.IsNullOrEmpty(reportDir))
            {
                Directory.CreateDirectory(reportDir);
                File.WriteAllText(Path.Combine(reportDir, "build_report.json"), report.ToString(Formatting.Indented));
            }
            foreach (var w in warnings) Debug.LogWarning($"Interiors: {w}");
            Debug.Log($"Interiors: built {scene.status} house '{scene.project}', variant '{variant.id}': {stats.pieces} pieces, " +
                      $"{stats.lights} lights, {stats.labels} room labels in {watch.Elapsed.TotalSeconds:F1} s");
            return root;
        }

        static SceneFile ReadScene(string path)
        {
            if (!File.Exists(path)) throw new SceneRejectedException($"{path} not found");
            SceneFile scene;
            try { scene = JsonConvert.DeserializeObject<SceneFile>(File.ReadAllText(path)); }
            catch (JsonException e) { throw new SceneRejectedException($"{path} is not valid JSON: {e.Message}"); }
            if (scene == null) throw new SceneRejectedException($"{path} is empty");
            if (string.IsNullOrEmpty(scene.schema_version) || !scene.schema_version.StartsWith(SupportedSchema))
                throw new SceneRejectedException($"scene.json schema {scene.schema_version} is not supported (expected {SupportedSchema}x)");
            if (scene.status != "draft" && scene.status != "confirmed")
                throw new SceneRejectedException($"unknown status '{scene.status}'");
            if (scene.floors == null || scene.floors.Count == 0) throw new SceneRejectedException("no floors");
            if (scene.variants == null || scene.variants.Count == 0) throw new SceneRejectedException("no variants");
            if (string.IsNullOrEmpty(scene.geometry)) throw new SceneRejectedException("no geometry file named");
            return scene;
        }

        /// <summary>Every mesh piece must sit where house.glb says, after glTF-to-Unity conversion.
        /// Catches an importer or axis mix-up before anything is built on top of it.</summary>
        static void CheckPlacement(GameObject root, GlbInfo info)
        {
            var byName = new Dictionary<string, Renderer>();
            foreach (var r in root.GetComponentsInChildren<MeshRenderer>(true))
            {
                byName[r.name] = r;
                if (r.transform.parent != null && !byName.ContainsKey(r.transform.parent.name)) byName[r.transform.parent.name] = r;
            }
            var problems = new List<string>();
            int checkedPieces = 0;
            foreach (var node in info.Nodes.Values.Where(n => n.HasMesh))
            {
                if (!byName.TryGetValue(node.Name, out var r)) { problems.Add($"{node.Name}: not imported"); continue; }
                Vector3 a = Coordinates.GltfToUnity(node.Min), b = Coordinates.GltfToUnity(node.Max);
                Vector3 min = Vector3.Min(a, b), max = Vector3.Max(a, b);
                var got = r.bounds;
                float off = Mathf.Max((got.min - min).magnitude, (got.max - max).magnitude);
                if (off > PlacementTolerance) problems.Add($"{node.Name}: {off * 1000f:F1} mm away from where house.glb puts it");
                checkedPieces++;
            }
            if (problems.Count > 0)
                throw new Exception($"{problems.Count} of {checkedPieces} pieces are not where house.glb puts them " +
                                    $"(importer or axis mix-up): {string.Join("; ", problems.Take(5))}");
            Debug.Log($"Interiors: all {checkedPieces} pieces are where house.glb puts them (within {PlacementTolerance * 1000f} mm).");
        }

        static void BuildWebGL(string scenePath, string outDir)
        {
            if (!BuildPipeline.IsBuildTargetSupported(BuildTargetGroup.WebGL, BuildTarget.WebGL))
                throw new BuildFailedException("WebGL support is not installed in this Unity editor (Unity Hub > Installs > Add modules > WebGL)");
            PlayerSettings.WebGL.compressionFormat = WebGLCompressionFormat.Brotli;
            PlayerSettings.WebGL.decompressionFallback = true;
            var report = BuildPipeline.BuildPlayer(new BuildPlayerOptions
            {
                scenes = new[] { scenePath },
                locationPathName = outDir,
                target = BuildTarget.WebGL,
                options = BuildOptions.None,
            });
            if (report.summary.result != UnityEditor.Build.Reporting.BuildResult.Succeeded)
                throw new BuildFailedException($"WebGL build {report.summary.result} with {report.summary.totalErrors} errors");
        }

        static string Sha256(string path)
        {
            using var sha = SHA256.Create();
            using var stream = File.OpenRead(path);
            return BitConverter.ToString(sha.ComputeHash(stream)).Replace("-", "").ToLowerInvariant();
        }

        static string GetArg(string name)
        {
            var args = Environment.GetCommandLineArgs();
            for (int i = 0; i < args.Length - 1; i++) if (args[i] == name) return args[i + 1];
            return null;
        }
    }
}
