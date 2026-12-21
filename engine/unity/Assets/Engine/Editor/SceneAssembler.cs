// Puts a house together in the open Unity scene from the imported house.glb and one variant of
// scene.json: the variant's material on each material slot, colliders, lights, room names,
// a site and sun, and the visitor with a spawn point per floor.
// It never builds or changes geometry, and nothing here is about a particular drawing.
using System;
using System.Collections.Generic;
using System.Linq;
using UnityEditor;
using UnityEngine;
using UnityEngine.Rendering;
using UnityEngine.Rendering.Universal;

namespace Interiors.Engine
{
    public class MissingMaterialException : Exception
    {
        public MissingMaterialException(string message) : base(message) { }
    }

    public class AssemblyStats
    {
        public int pieces;
        public int colliders;
        public int lights;
        public int labels;
        public List<string> unknownNodes = new List<string>();
    }

    public static class SceneAssembler
    {
        public const string PlayerName = "Visitor";
        const float LumensPerIntensity = 800f; // a 800 lm ceiling light = intensity 1
        const float LightRange = 7f;
        static readonly Color GroundColour = new Color(0.42f, 0.50f, 0.36f);

        /// <summary>The materials of a variant, from the library. Throws if any is missing.</summary>
        public static Dictionary<string, Material> LoadMaterials(SceneVariant variant)
        {
            var found = new Dictionary<string, Material>();
            var missing = new List<string>();
            foreach (var id in variant.materials.Values.Distinct())
            {
                var m = AssetDatabase.LoadAssetAtPath<Material>($"{ProjectSetup.MaterialsDir}/{id}.mat");
                if (m == null) missing.Add(id);
                else found[id] = m;
            }
            if (missing.Count > 0)
                throw new MissingMaterialException(
                    $"variant '{variant.id}' uses materials not in the library ({ProjectSetup.MaterialsDir}): {string.Join(", ", missing)}");
            return found;
        }

        public static GameObject Assemble(SceneFile scene, SceneVariant variant, GameObject glb, GlbInfo info,
                                          string generatedDir, out AssemblyStats stats)
        {
            stats = new AssemblyStats();
            var materials = LoadMaterials(variant);
            var root = new GameObject(string.IsNullOrEmpty(scene.project) ? "House" : scene.project);

            var house = UnityEngine.Object.Instantiate(glb, root.transform);
            house.name = "Building";
            foreach (var mr in house.GetComponentsInChildren<MeshRenderer>(true))
            {
                var node = Find(info, mr.transform);
                if (node == null) { stats.unknownNodes.Add(mr.name); continue; }
                if (!variant.materials.TryGetValue(node.Slot, out var materialId))
                    throw new MissingMaterialException($"variant '{variant.id}' has no material for slot '{node.Slot}' ({node.Name})");
                var material = materials[materialId];
                mr.sharedMaterials = Enumerable.Repeat(material, Math.Max(1, mr.sharedMaterials.Length)).ToArray();
                if (material.renderQueue >= (int)RenderQueue.Transparent) mr.shadowCastingMode = ShadowCastingMode.Off;
                if (node.Collide)
                {
                    var mf = mr.GetComponent<MeshFilter>();
                    if (mf != null && mf.sharedMesh != null)
                    {
                        mr.gameObject.AddComponent<MeshCollider>().sharedMesh = mf.sharedMesh;
                        stats.colliders++;
                    }
                }
                GameObjectUtility.SetStaticEditorFlags(mr.gameObject, StaticEditorFlags.BatchingStatic | StaticEditorFlags.ContributeGI);
                stats.pieces++;
            }

            stats.lights = AddLights(variant, root.transform);
            stats.labels = AddLabels(scene, root.transform, generatedDir);
            AddGround(root, house, generatedDir);
            AddSunAndAtmosphere(root, generatedDir);
            AddVisitor(scene, root.transform);
            return root;
        }

        /// <summary>The glb node a renderer came from: its own GameObject, or its parent if the importer split it.</summary>
        static GlbInfo.Node Find(GlbInfo info, Transform t)
        {
            for (int up = 0; up < 2 && t != null; up++, t = t.parent)
                if (info.Nodes.TryGetValue(t.name, out var node) && node.HasMesh) return node;
            return null;
        }

        static int AddLights(SceneVariant variant, Transform parent)
        {
            var group = new GameObject("Lights").transform;
            group.SetParent(parent, false);
            foreach (var l in variant.lights ?? new List<SceneLight>())
            {
                var go = new GameObject($"Light {l.room}");
                go.transform.SetParent(group, false);
                go.transform.position = Coordinates.SceneToUnity(l.pos);
                var light = go.AddComponent<Light>();
                light.type = LightType.Point;
                light.range = LightRange;
                light.intensity = l.lumens / LumensPerIntensity;
                light.useColorTemperature = l.kelvin > 0f;
                if (l.kelvin > 0f) light.colorTemperature = l.kelvin;
                light.shadows = LightShadows.None;
            }
            return group.childCount;
        }

        // Room names lying on the floor: useful while checking a draft. Hidden behind walls (Shaders/Label.shader).
        static int AddLabels(SceneFile scene, Transform parent, string generatedDir)
        {
            var group = new GameObject("Room Labels").transform;
            group.SetParent(parent, false);
            var font = Resources.GetBuiltinResource<Font>("LegacyRuntime.ttf");
            var material = LabelMaterial(font, generatedDir);
            foreach (var r in scene.rooms ?? new List<SceneRoom>())
            {
                if (string.IsNullOrEmpty(r.name) || r.label_pos == null) continue;
                var go = new GameObject(r.name);
                go.transform.SetParent(group, false);
                go.transform.position = Coordinates.SceneToUnity(r.label_pos) + new Vector3(0f, 0.02f, 0f);
                go.transform.rotation = Quaternion.Euler(90f, 0f, 0f);
                var tm = go.AddComponent<TextMesh>();
                tm.text = r.name;
                tm.font = font;
                tm.fontSize = 48;
                tm.characterSize = 0.04f;
                tm.anchor = TextAnchor.MiddleCenter;
                tm.alignment = TextAlignment.Center;
                tm.color = new Color(0.15f, 0.25f, 0.45f);
                var mr = go.GetComponent<MeshRenderer>();
                mr.sharedMaterial = material;
                mr.shadowCastingMode = ShadowCastingMode.Off;
            }
            return group.childCount;
        }

        static Material LabelMaterial(Font font, string generatedDir)
        {
            var shader = Shader.Find("Interiors/Label");
            if (shader == null)
            {
                Debug.LogWarning("Interiors: shader Interiors/Label not found; room names will show through walls.");
                return font.material;
            }
            var m = new Material(shader) { name = "label", mainTexture = font.material.mainTexture };
            AssetDatabase.CreateAsset(m, $"{generatedDir}/label.mat");
            return m;
        }

        // A plain site around the building, just under its lowest point, so it doesn't float.
        static void AddGround(GameObject root, GameObject house, string generatedDir)
        {
            var renderers = house.GetComponentsInChildren<MeshRenderer>();
            if (renderers.Length == 0) return;
            var bounds = renderers[0].bounds;
            foreach (var r in renderers) bounds.Encapsulate(r.bounds);
            var ground = GameObject.CreatePrimitive(PrimitiveType.Plane); // 10 x 10 m, with a collider
            ground.name = "Site";
            ground.transform.SetParent(root.transform, false);
            ground.transform.position = new Vector3(bounds.center.x, bounds.min.y - 0.01f, bounds.center.z);
            float size = Mathf.Max(bounds.size.x, bounds.size.z) * 3f / 10f;
            ground.transform.localScale = new Vector3(size, 1f, size);
            bool urp = GraphicsSettings.defaultRenderPipeline != null;
            var m = new Material(Shader.Find(urp ? "Universal Render Pipeline/Lit" : "Standard")) { name = "site", color = GroundColour };
            AssetDatabase.CreateAsset(m, $"{generatedDir}/site.mat");
            ground.GetComponent<MeshRenderer>().sharedMaterial = m;
        }

        static void AddSunAndAtmosphere(GameObject root, string generatedDir)
        {
            var sunGo = new GameObject("Sun");
            sunGo.transform.SetParent(root.transform, false);
            sunGo.transform.rotation = Quaternion.Euler(48f, -35f, 0f);
            var sun = sunGo.AddComponent<Light>();
            sun.type = LightType.Directional;
            sun.shadows = LightShadows.Soft;
            sun.intensity = 1.3f;
            sun.useColorTemperature = true;
            sun.colorTemperature = 5600f;
            RenderSettings.sun = sun;
            var sky = AssetDatabase.GetBuiltinExtraResource<Material>("Default-Skybox.mat");
            if (sky != null) RenderSettings.skybox = sky;

            if (GraphicsSettings.defaultRenderPipeline == null) return;
            var profile = ScriptableObject.CreateInstance<VolumeProfile>();
            AssetDatabase.CreateAsset(profile, $"{generatedDir}/PostProcessing.asset");
            T Add<T>() where T : VolumeComponent
            {
                var c = profile.Add<T>(true);
                c.name = typeof(T).Name;
                AssetDatabase.AddObjectToAsset(c, profile);
                return c;
            }
            Add<Tonemapping>().mode.Override(TonemappingMode.ACES);
            var bloom = Add<Bloom>();
            bloom.intensity.Override(0.3f);
            bloom.threshold.Override(1.1f);
            Add<ColorAdjustments>().postExposure.Override(0.35f);
            EditorUtility.SetDirty(profile);

            var volGo = new GameObject("Post Processing");
            volGo.transform.SetParent(root.transform, false);
            var vol = volGo.AddComponent<Volume>();
            vol.isGlobal = true;
            vol.sharedProfile = profile;
        }

        static void AddVisitor(SceneFile scene, Transform parent)
        {
            var spawns = new GameObject("Spawn Points").transform;
            spawns.SetParent(parent, false);
            var floorSpawns = new List<Transform>();
            foreach (var f in scene.floors.OrderBy(f => f.level))
            {
                if (f.spawn == null) continue;
                var s = new GameObject($"Floor {f.level}").transform;
                s.SetParent(spawns, false);
                s.SetPositionAndRotation(Coordinates.SceneToUnity(f.spawn.pos) + new Vector3(0f, 0.05f, 0f), Coordinates.YawToUnity(f.spawn.yaw));
                floorSpawns.Add(s);
            }

            var player = new GameObject(PlayerName);
            player.transform.SetParent(parent, false);
            var arrive = scene.spawn ?? scene.floors[0].spawn;
            player.transform.SetPositionAndRotation(Coordinates.SceneToUnity(arrive.pos) + new Vector3(0f, 0.05f, 0f),
                                                    Coordinates.YawToUnity(arrive.yaw));
            var cc = player.AddComponent<CharacterController>();
            cc.height = 1.6f;
            cc.radius = 0.2f;
            cc.center = new Vector3(0f, 0.82f, 0f);
            cc.stepOffset = 0.3f;
            cc.skinWidth = 0.03f;
            cc.slopeLimit = 50f;
            var walk = player.AddComponent<WalkthroughController>();
            walk.floorSpawns = floorSpawns.ToArray();

            var camGo = new GameObject("Eye") { tag = "MainCamera" };
            camGo.transform.SetParent(player.transform, false);
            camGo.transform.localPosition = new Vector3(0f, 1.5f, 0f);
            var cam = camGo.AddComponent<Camera>();
            cam.nearClipPlane = 0.05f;
            camGo.AddComponent<AudioListener>();
            if (GraphicsSettings.defaultRenderPipeline != null)
            {
                var extra = camGo.AddComponent<UniversalAdditionalCameraData>();
                extra.renderPostProcessing = true;
                extra.antialiasing = AntialiasingMode.SubpixelMorphologicalAntiAliasing;
                extra.antialiasingQuality = AntialiasingQuality.High;
            }
        }
    }
}
