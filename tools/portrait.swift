// 把角色圖做成遊戲用的立繪與頭像（只能在 macOS 14 以上執行，用系統內建的 Vision，不需要裝任何套件）。
// 1. 去背：Vision 找出人物，背景變透明 → web/img/characters/<id>.png（右邊的大張立繪）
// 2. 頭像：tools/face.swift 以整顆頭為中心裁成正方形 → web/img/characters/<id>-face.png（頭像列、對話紀錄、確認頁）
// 用法：swift tools/portrait.swift 原圖 角色id
import AppKit
import CoreImage
import Vision

let args = CommandLine.arguments
guard args.count == 3 else { print("用法：swift tools/portrait.swift 原圖 角色id"); exit(1) }
let src = URL(fileURLWithPath: args[1]), id = args[2]
let out = URL(fileURLWithPath: "web/img/characters")
guard let input = CIImage(contentsOf: src) else { print("讀不到圖片：\(src.path)"); exit(1) }
let ctx = CIContext()
let handler = VNImageRequestHandler(ciImage: input)

func save(_ image: CIImage, _ name: String) {
    let url = out.appendingPathComponent(name)
    try! ctx.writePNGRepresentation(of: image, to: url, format: .RGBA8, colorSpace: CGColorSpace(name: CGColorSpace.sRGB)!)
    print("✅ \(url.path)（\(Int(image.extent.width))×\(Int(image.extent.height))）")
}

// 1. 去背
let mask = VNGenerateForegroundInstanceMaskRequest()
try handler.perform([mask])
guard let obs = mask.results?.first else { print("找不到人物，沒辦法去背"); exit(1) }
let buffer = try obs.generateMaskedImage(ofInstances: obs.allInstances, from: handler, croppedToInstancesExtent: true)
let cut = CIImage(cvPixelBuffer: buffer)
save(cut, "\(id).png")

// 2. 頭像：交給 tools/face.swift，以整顆頭（臉＋頭髮）為中心裁正方形
let face = Process()
face.executableURL = URL(fileURLWithPath: "/usr/bin/env")
face.arguments = ["swift", "tools/face.swift", out.appendingPathComponent("\(id).png").path, out.appendingPathComponent("\(id)-face.png").path]
try face.run()
face.waitUntilExit()
