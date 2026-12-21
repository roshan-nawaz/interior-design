// Check pictures of a build, made headless: the outside, each floor cut open from above
// (floors over it and the roof hidden), and what the visitor sees on arrival.
// Only for checking a build without opening the editor; stills for clients come from Blender.
using System;
using System.Collections.Generic;
using System.IO;
using UnityEngine;
using UnityEngine.Rendering;
using UnityEngine.Rendering.Universal;

namespace Interiors.Engine
{
    public static class Previews
    {
        public static List<string> Write(GameObject root, string folder)
        {
            var written = new List<string>();
            Directory.CreateDirectory(folder);
            var camGo = new GameObject("Preview Camera");
            try
            {
                var cam = camGo.AddComponent<Camera>();
                cam.fieldOfView = 40f;
                cam.nearClipPlane = 0.1f;
                cam.farClipPlane = 1000f;
                if (GraphicsSettings.defaultRenderPipeline != null)
                    camGo.AddComponent<UniversalAdditionalCameraData>().renderPostProcessing = true;

                var building = root.transform.Find("Building");
                var floors = new List<Transform>();
                if (building != null)
                    foreach (var t in building.GetComponentsInChildren<Transform>(true))
                        if (t.parent != null && t.name.Length >= 2 && t.name[0] == 'L' && char.IsDigit(t.name[1]) && !t.name.Contains("/"))
                            floors.Add(t); // the floor groups "L0", "L1" ...
                floors.Sort((a, b) => string.CompareOrdinal(a.name, b.name));

                var all = Bounds(building != null ? building.gameObject : root);
                Aim(cam, all.center + new Vector3(-0.6f, 0.55f, -0.75f).normalized * all.extents.magnitude * 2.2f, all.center);
                written.Add(Shot(cam, Path.Combine(folder, "outside.png")));

                for (int i = 0; i < floors.Count; i++)
                {
                    for (int j = 0; j < floors.Count; j++) floors[j].gameObject.SetActive(j <= i);
                    var roofs = new List<GameObject>();
                    foreach (Transform piece in floors[i])
                        if (piece.name.Contains("/roof/")) { piece.gameObject.SetActive(false); roofs.Add(piece.gameObject); }
                    var fb = Bounds(floors[i].gameObject);
                    Aim(cam, fb.center + new Vector3(-0.35f, 1.1f, -0.75f).normalized * fb.extents.magnitude * 2.0f, fb.center);
                    written.Add(Shot(cam, Path.Combine(folder, $"floor_{floors[i].name}.png")));
                    foreach (var r in roofs) r.SetActive(true);
                }
                foreach (var f in floors) f.gameObject.SetActive(true);

                var eye = root.transform.Find($"{SceneAssembler.PlayerName}/Eye");
                if (eye != null)
                {
                    cam.fieldOfView = 70f;
                    cam.nearClipPlane = 0.05f;
                    Aim(cam, eye.position, eye.position + eye.forward);
                    written.Add(Shot(cam, Path.Combine(folder, "eye.png")));
                }
            }
            catch (Exception e)
            {
                Debug.LogWarning($"Interiors: previews failed ({e.Message}); the build itself is fine.");
            }
            finally
            {
                UnityEngine.Object.DestroyImmediate(camGo);
            }
            return written;
        }

        static Bounds Bounds(GameObject go)
        {
            var renderers = go.GetComponentsInChildren<MeshRenderer>();
            var b = renderers.Length > 0 ? renderers[0].bounds : new Bounds(go.transform.position, Vector3.one);
            foreach (var r in renderers) b.Encapsulate(r.bounds);
            return b;
        }

        static void Aim(Camera cam, Vector3 from, Vector3 to)
        {
            cam.transform.position = from;
            cam.transform.LookAt(to);
        }

        static string Shot(Camera cam, string path, int width = 1600, int height = 1000)
        {
            var rt = new RenderTexture(width, height, 24, RenderTextureFormat.ARGB32, RenderTextureReadWrite.sRGB);
            var request = new RenderPipeline.StandardRequest { destination = rt };
            if (GraphicsSettings.defaultRenderPipeline != null && RenderPipeline.SupportsRenderRequest(cam, request))
                RenderPipeline.SubmitRenderRequest(cam, request);
            else
            {
                cam.targetTexture = rt;
                cam.Render();
                cam.targetTexture = null;
            }
            var previous = RenderTexture.active;
            RenderTexture.active = rt;
            var tex = new Texture2D(width, height, TextureFormat.RGB24, false);
            tex.ReadPixels(new Rect(0, 0, width, height), 0, 0);
            tex.Apply();
            RenderTexture.active = previous;
            File.WriteAllBytes(path, tex.EncodeToPNG());
            UnityEngine.Object.DestroyImmediate(tex);
            rt.Release();
            UnityEngine.Object.DestroyImmediate(rt);
            return path;
        }
    }
}
