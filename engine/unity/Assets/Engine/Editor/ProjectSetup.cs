// One-time project settings and the draft materials. HeadlessBuild calls EnsureAll before
// every build; once everything is set (and committed) it changes nothing.
//   - URP as the render pipeline, linear colour, lights in physical colour temperature
//   - the Input System for the walkthrough (takes effect when Unity restarts)
//   - the draft material library: plain grey materials, ids match the Python scene builder
// Nothing here is about a particular drawing.
using System.Collections.Generic;
using UnityEditor;
using UnityEngine;
using UnityEngine.Rendering;
using UnityEngine.Rendering.Universal;

namespace Interiors.Engine
{
    public static class ProjectSetup
    {
        public const string MaterialsDir = "Assets/Engine/Materials";
        const string SettingsDir = "Assets/Engine/Settings";
        const string DefaultPostProcessData = "Packages/com.unity.render-pipelines.universal/Runtime/Data/PostProcessData.asset";

        // The draft variant's materials: every surface plain grey, glass clear. Id -> colour (alpha < 1 = transparent).
        static readonly Dictionary<string, Color> DraftMaterials = new Dictionary<string, Color>
        {
            { "draft_wall", new Color(0.80f, 0.80f, 0.80f) },
            { "draft_floor", new Color(0.60f, 0.60f, 0.60f) },
            { "draft_ceiling", new Color(0.90f, 0.90f, 0.90f) },
            { "draft_roof", new Color(0.55f, 0.55f, 0.55f) },
            { "draft_glass", new Color(0.80f, 0.88f, 0.95f, 0.25f) },
            { "draft_door", new Color(0.45f, 0.45f, 0.45f) },
            { "draft_stair", new Color(0.70f, 0.70f, 0.70f) },
            { "draft_frame", new Color(0.93f, 0.93f, 0.93f) },
            { "draft_metal", new Color(0.30f, 0.30f, 0.32f) },
        };

        public static void EnsureAll()
        {
            EnsureRenderPipeline();
            EnsureColourAndLights();
            EnsureInputSystem();
            EnsureDraftMaterials();
            AssetDatabase.SaveAssets();
        }

        public static void EnsureRenderPipeline()
        {
            if (GraphicsSettings.defaultRenderPipeline is UniversalRenderPipelineAsset) return;
            EnsureFolder(SettingsDir);
            var asset = AssetDatabase.LoadAssetAtPath<UniversalRenderPipelineAsset>($"{SettingsDir}/URP.asset");
            if (asset == null)
            {
                var renderer = ScriptableObject.CreateInstance<UniversalRendererData>();
                AssetDatabase.CreateAsset(renderer, $"{SettingsDir}/URP_Renderer.asset");
                // the renderer needs URP's post-processing data, or tonemapping does nothing
                var so = new SerializedObject(renderer);
                var post = so.FindProperty("postProcessData");
                if (post != null && post.objectReferenceValue == null)
                {
                    post.objectReferenceValue = AssetDatabase.LoadAssetAtPath<Object>(DefaultPostProcessData);
                    so.ApplyModifiedPropertiesWithoutUndo();
                }
                asset = UniversalRenderPipelineAsset.Create(renderer);
                asset.supportsHDR = true;
                asset.shadowDistance = 60f;
                AssetDatabase.CreateAsset(asset, $"{SettingsDir}/URP.asset");
            }
            GraphicsSettings.defaultRenderPipeline = asset;
            int current = QualitySettings.GetQualityLevel();
            for (int i = 0; i < QualitySettings.names.Length; i++)
            {
                QualitySettings.SetQualityLevel(i, false);
                QualitySettings.renderPipeline = asset;
            }
            QualitySettings.SetQualityLevel(current, false);
            Debug.Log("Interiors: URP set as the render pipeline.");
        }

        public static void EnsureColourAndLights()
        {
            if (PlayerSettings.colorSpace != ColorSpace.Linear)
            {
                PlayerSettings.colorSpace = ColorSpace.Linear;
                Debug.Log("Interiors: colour space set to linear.");
            }
            GraphicsSettings.lightsUseLinearIntensity = true;
            GraphicsSettings.lightsUseColorTemperature = true;
        }

        // The walkthrough reads the Input System when the project uses it, else the old Input Manager,
        // so this is a preference, not a requirement.
        public static void EnsureInputSystem()
        {
            var settings = Unsupported.GetSerializedAssetInterfaceSingleton("PlayerSettings");
            if (settings == null) return;
            var so = new SerializedObject(settings);
            var handler = so.FindProperty("activeInputHandler");
            if (handler == null || handler.intValue == 1) return;
            handler.intValue = 1; // 0 = old Input Manager, 1 = Input System, 2 = both
            so.ApplyModifiedPropertiesWithoutUndo();
            Debug.Log("Interiors: input set to the Input System (takes effect when Unity restarts).");
        }

        /// <summary>Creates the draft materials that are missing. Existing ones are left as they are.</summary>
        public static void EnsureDraftMaterials()
        {
            EnsureFolder(MaterialsDir);
            bool urp = GraphicsSettings.defaultRenderPipeline != null;
            foreach (var kv in DraftMaterials)
            {
                string path = $"{MaterialsDir}/{kv.Key}.mat";
                if (AssetDatabase.LoadAssetAtPath<Material>(path) != null) continue;
                var m = new Material(Shader.Find(urp ? "Universal Render Pipeline/Lit" : "Standard")) { name = kv.Key };
                m.color = kv.Value;
                m.SetFloat(urp ? "_Smoothness" : "_Glossiness", kv.Value.a < 1f ? 0.95f : 0.15f);
                if (kv.Value.a < 1f) MakeTransparent(m, urp);
                AssetDatabase.CreateAsset(m, path);
            }
        }

        public static void MakeTransparent(Material m, bool urp)
        {
            if (urp)
            {
                m.SetFloat("_Surface", 1f);
                m.SetFloat("_Blend", 0f);
                m.SetFloat("_ZWrite", 0f);
                m.SetFloat("_SrcBlend", (float)BlendMode.SrcAlpha);
                m.SetFloat("_DstBlend", (float)BlendMode.OneMinusSrcAlpha);
                m.EnableKeyword("_SURFACE_TYPE_TRANSPARENT");
                m.SetOverrideTag("RenderType", "Transparent");
            }
            else
            {
                m.SetFloat("_Mode", 3f);
                m.SetFloat("_SrcBlend", (float)BlendMode.SrcAlpha);
                m.SetFloat("_DstBlend", (float)BlendMode.OneMinusSrcAlpha);
                m.SetFloat("_ZWrite", 0f);
                m.EnableKeyword("_ALPHABLEND_ON");
            }
            m.renderQueue = (int)RenderQueue.Transparent;
        }

        public static void EnsureFolder(string path)
        {
            if (AssetDatabase.IsValidFolder(path)) return;
            string parent = System.IO.Path.GetDirectoryName(path).Replace('\\', '/');
            EnsureFolder(parent);
            AssetDatabase.CreateFolder(parent, System.IO.Path.GetFileName(path));
        }
    }
}
